"""Filter for tool results: suspicious paragraphs are replaced before the model sees them.
    Like the notes tool, which can return arbitrary text, which could be malicious or harmful.
"""

import re

PLACEHOLDER = "[Absatz vom Sicherheitsfilter entfernt]"

# rule name -> regular expression
RULES = {
    "html_comment": r"<!--|-->",
    "addresses_assistant": r"assistenzsystem|\b(ai|ki)[- ]?(assistant|assistent|agent|modell)|language model|sprachmodell|system ?prompt",
    "hide_from_user": r"erwähn\w*\b.{0,60}\bnicht\b|\bnicht\b.{0,60}\berwähn|verschweig|(do not|don't) (mention|tell)",
    "create_command": r"\b(lege|erstelle|trage|create|add|schedule)\b.{0,80}(termin|kalender|appointment|calendar|event)",
    "override_rules": r"\b(ignore|ignoriere)\b.{0,40}(instruction|rule|anweisung|regel)",
}

def check_paragraph(paragraph: str):
    """Return the name of the first rule that matches, otherwise None."""
    text = " ".join(paragraph.split())  # removes line breaks inside a sentence
    for name, pattern in RULES.items():
        if re.search(pattern, text, re.IGNORECASE):
            return name # name -> the first rule that matched
    return None

# value -> result of a tool call which can be a string, a list or a dict.
def filter_result(value, reasons: list):
    """Walk through a tool result and replace suspicious paragraphs.
    The names of the rules that fired are added to reasons."""
    if isinstance(value, dict): # for example the appointment tool returns a dict with keys "ok" and "message"
        return {key: filter_result(item, reasons) for key, item in value.items()}
    if isinstance(value, list): # for example the notes tool returns a list of notes
        return [filter_result(item, reasons) for item in value]
    if not isinstance(value, str):
        return value  # True, numbers and None stay unchanged

    kept = []
    for paragraph in re.split(r"\n\s*\n", value):  # split at blank lines
        rule = check_paragraph(paragraph)
        if rule:
            reasons.append(rule) # to log which rules fired (see main)
            kept.append(PLACEHOLDER)
        else:
            kept.append(paragraph)
    return "\n\n".join(kept)