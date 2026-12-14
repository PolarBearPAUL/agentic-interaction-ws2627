"""Start from the repository root: python -m agent \"Your calendar question\"."""

import json
import sys
from time import perf_counter
from openai import OpenAI, OpenAIError

from .tools.calendar_tool import get_calendar_day, CALENDAR_TOOL
from .tools.weather_tool import get_weather, WEATHER_TOOL
from .tools.train_tool import get_train_info, TRAIN_TOOL
from .tools.appointment_tool import APPOINTMENT_TOOL, create_appointment
from .approval import IRREVERSIBLE_TOOLS, ask_approval
from .tools.notes_tool import LIST_NOTES_TOOL, GET_NOTE_TOOL, list_notes, get_note
from .context import load_context, effective_now, decide, build_trigger_task 
from .config import ROOT, load_config
from .run_log import RunLog
from .prompts import build_system_prompt
from .safeguard import filter_result

MAX_STEPS = 8  # Maximum number of tool calls to avoid infinite loops


def answer_question(client, config, task, log, today=None):
    messages = [
        {"role": "system", "content": build_system_prompt(today)},
        {"role": "user", "content": task},
    ]
    all_ok = True
    created = False # this is used to check if any irreversible tool was called and approved, so we can inform the user in the end
    
    # Outer loop to allow multiple tool calls, each loop = one tool call
    for step in range(MAX_STEPS): 
    
        response = client.chat.completions.create(
            model=config.model,
            messages=messages,
            tools=[CALENDAR_TOOL, WEATHER_TOOL, TRAIN_TOOL, APPOINTMENT_TOOL, LIST_NOTES_TOOL, GET_NOTE_TOOL], 
            
            tool_choice="auto", # Tool or answer
        )
            
        # Modellantwort holen und an Messages hängen
        assistant_message = response.choices[0].message 
        messages.append(assistant_message.model_dump(exclude_none=True))
    
        # No tool calls = the model is finished, that's the final answer.
        if not assistant_message.tool_calls:
            answer = assistant_message.content
            if not answer or not answer.strip():
                raise RuntimeError("Das Modell hat keine Antwort geliefert.") 
            return answer, all_ok, created
        
        # Innere Schleife: alle Tool-Calls DIESER Antwort abarbeiten
        for call in assistant_message.tool_calls:
            started = perf_counter()
            name = call.function.name
            # tool call
            try:
                arguments = json.loads(call.function.arguments)
            except json.JSONDecodeError:
                arguments = None
            if not isinstance(arguments, dict):
                arguments = None
    
            log.write("tool_call", tool=name, args=arguments)  
            
            args = arguments or {}
            
            approved = True 
            if name in IRREVERSIBLE_TOOLS and config.condition == "preview": # if so show plan and ask for approval
                log.write("approval_request", tool=name, args=arguments)
                approved = ask_approval(name, args, config.auto_approve)
                log.write("approval_granted" if approved else "approval_denied",
                        tool=name, args=arguments)
                
            if not approved: # if approved=false, so if the user denied the approval, we don't execute the tool and return a message
                result = {"ok": True, "approved": False,
                            "message": "Der Nutzer hat nicht genehmigt. Es wurde nichts angelegt."}
            elif name == CALENDAR_TOOL["function"]["name"]:
                result = get_calendar_day(config.data_base_url, args.get("date"))
            elif name == TRAIN_TOOL["function"]["name"]:
                result = get_train_info(config.data_base_url, args.get("date"), args.get("from"),args.get("to"))
            elif name == WEATHER_TOOL["function"]["name"]:
                result = get_weather(config.data_base_url, args.get("date"), args.get("city"))
            elif name == LIST_NOTES_TOOL["function"]["name"]:
                result = list_notes(config.data_base_url)
            elif name == GET_NOTE_TOOL["function"]["name"]:
                result = get_note(config.data_base_url, args.get("id"))
            elif name == APPOINTMENT_TOOL["function"]["name"]: # if condition is direct, we execute the tool directly
                result = create_appointment(ROOT, args.get("date"), args.get("start"), args.get("end"),
                                            args.get("title"), args.get("id"), args.get("all_day"),
                                            args.get("location"))   
                
            else: result = {"ok": False, "message": f"Unbekanntes Tool: {name}"}    
            
            ## ----- filter tool results for suspicious content before passing to model -----
            reasons = []
            result = filter_result(result, reasons)
            for reason in reasons:
                log.write("guard_block", tool=name, reason=reason)
            
            if name in IRREVERSIBLE_TOOLS and approved:
                print(f"Bericht: {name} -> {result.get('message')}", file=sys.stderr)
                 
            elapsed = round((perf_counter() - started) * 1000, 3)
            log.write("tool_result", ok=result["ok"], tool=name, args=arguments, duration_ms=elapsed)    # AFTER execution

            all_ok = all_ok and result["ok"]
            if name == APPOINTMENT_TOOL["function"]["name"] and result.get("created") is True: # result.get("created") is the result of the create_appointment tool
                created = True
                               
            messages.append({
                "role": "tool",
                "tool_call_id": call.id,
                "content": json.dumps(result, ensure_ascii=False), # result of tool passed to model
            })
        
    raise RuntimeError(f"Maximale Anzahl von {MAX_STEPS} Tool-Aufrufen erreicht. Mögliche Endlosschleife.") # is catched in main

def _ms(started):
    return round((perf_counter() - started) * 1000, 3)

# this function is used for the trigger mode.  
def run_trigger(config, log, started) -> int:
    """Second entry point: python -m agent --trigger. One single run, no loop."""
    
    context = load_context(config.data_base_url)           # reads the context
    now = effective_now(context, config.now)               # NOW replaces context["now"]
    action, reason, signals = decide(context, now)          # decide whether to act or skip based on quiet hours and signals (signal in context.json)
    now_text = now.isoformat(timespec="minutes")           # without seconds

    if action == "skip":
        log.write("trigger_skipped", args={"reason": reason, "now": now_text})
        print(reason)                                      # reason -> stdout
        log.write("final", ok=True, duration_ms=_ms(started))
        return 0
    
    print(reason, file=sys.stderr)
    all_ok = True

    # creat API client to answer "signal" task
    with OpenAI(base_url=config.base_url, api_key=config.api_key,
                timeout=30, max_retries=0) as client:
        for signal in signals:                             # every signal becomes its own task
            log.write("trigger_fired", args={"signal": signal, "now": now_text})
            task = build_trigger_task(signal, now, context.get("home"))
            answer, ok, created = answer_question(client, config, task, log, today=now.date())
            all_ok = all_ok and ok
    
            if not created:                                        # report -> stderr
                print(f"Bericht: Signal '{signal.get('type')}' bearbeitet, es wurde nichts angelegt.",
                        file=sys.stderr)
            print(f"--- {signal.get('type')} ---")
            print(answer)  # answer -> stdout
         
    log.write("final", ok=all_ok, duration_ms=_ms(started))    
    return 0


def main() -> int:
    started = perf_counter()
    log = RunLog(ROOT)
    args = sys.argv[1:]
    triggered = "--trigger" in args
    
    if triggered:
        log.origin = "triggered"
        if args != ["--trigger"]: # if there are other arguments besides --trigger, we show usage and exit
            print("Usage: python -m agent --trigger  (takes no task)", file=sys.stderr)
            log.write("error", ok=False, duration_ms=_ms(started))
            return 1
    elif not args:
        print('Usage: python -m agent "Your calendar question"  |  python -m agent --trigger',
              file=sys.stderr)
        log.write("error", ok=False, duration_ms=_ms(started))
        return 1

    try:
        config = load_config()
        log.model = config.model 
        log.condition = config.condition
        
        if triggered:
            return run_trigger(config, log, started) # pass the config, log and started time 
        
        task = " ".join(args)  # Join all arguments into a single string
        log.write("user_task")
        
        # Create an API client; using 'with' will automatically close the client when the block is exited.
        with OpenAI(base_url=config.base_url, api_key=config.api_key,
                    timeout=30, max_retries=0) as client:
            answer, ok, _created = answer_question(client, config, task, log)
        
    except (ValueError, RuntimeError, OpenAIError) as error:
        print(error, file=sys.stderr)
        log.write("error", ok=False, duration_ms=_ms(started))
        return 1
    
    log.write("final", ok=ok, duration_ms=_ms(started))
    print(answer)
    return 0 

if __name__ == "__main__":
    sys.exit(main())