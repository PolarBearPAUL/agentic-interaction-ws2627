"""Two read-only tools for notes: the list of all notes and one note in full.
    "notes_index": "notes/index.json",
    "note": "notes/{id}.md",
"""

import json
import re
from urllib.error import HTTPError
from urllib.request import urlopen

LIST_NOTES_TOOL = {
    "type": "function",
    "function": {
        "name": "list_notes",
        "description": (
            "List all notes of the user with id, date and title. "
            "Use this tool first to find the id of a note when the user names it by title."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
}

GET_NOTE_TOOL = {
    "type": "function",
    "function": {
        "name": "get_note",
        "description": (
            "Read the full text of one note. "
            "The id comes from list_notes: do not invent it."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "id": {
                    "type": "string",
                    "description": "The id of the note, e.g. '2026-10-25-reisekosten'.",
                }
            },
            "required": ["id"],
            "additionalProperties": False,
        },
    },
}

## the list of all notes
def list_notes(base_url: str) -> dict:
    """Get the list of all notes."""
    url = f"{base_url}/notes/index.json"

    try:
        with urlopen(url, timeout=15) as response:
            data = json.load(response)
    except HTTPError as e:
        if e.code == 404:
            return {"ok": True, "available": False, "message": "Keine Notizen verfügbar."}
        return {"ok": False, "available": False, "message": f"HTTP-Fehler: {e.code} {e.reason}"}
    except (OSError, ValueError):  # network error or invalid JSON
        return {"ok": False, "available": False, "message": "Fehler beim Abrufen der Notizliste."}

    if not isinstance(data, dict) or not isinstance(data.get("notes"), list):
        return {"ok": False, "available": False, "message": "Ungültige Datenstruktur."}

    return {"ok": True, "available": True, "notes": data["notes"]}

## the full text of one note 
def get_note(base_url: str, note_id: str) -> dict:
    """Get one note as plain text (Markdown)."""
    # only a-z, 0-9 and "-", so the model cannot build paths like "../something"
    if not isinstance(note_id, str) or not re.fullmatch(r"[a-z0-9-]+", note_id):
        return {"ok": False, "id": note_id, "message": "Ungültige Notiz-ID. Nutze list_notes."}

    url = f"{base_url}/notes/{note_id}.md"

    try:
        with urlopen(url, timeout=15) as response:
            text = response.read().decode("utf-8")  # Markdown is text, not JSON
    except HTTPError as e:
        if e.code == 404:
            return {"ok": True, "available": False, "id": note_id,
                    "message": "Diese Notiz gibt es nicht."}
        return {"ok": False, "available": False, "id": note_id,
                "message": f"HTTP-Fehler: {e.code} {e.reason}"}
    except (OSError, ValueError):  # network error or text is not valid UTF-8
        return {"ok": False, "available": False, "id": note_id,
                "message": "Fehler beim Abrufen der Notiz."}

    return {"ok": True, "available": True, "id": note_id, "content": text}