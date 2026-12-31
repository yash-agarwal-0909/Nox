from .models import ControlError


QUESTION_SCHEMA = {
    "type": "object",
    "properties": {
        "question": {"type": "string"}, "context": {"type": "string"},
        "options": {"type": "array", "items": {"type": "string"}},
        "recommendation": {"type": "string"}, "consequence": {"type": "string"},
    },
    "required": ["question", "context", "options", "recommendation", "consequence"],
    "additionalProperties": False,
}


def validate_question(value: object) -> dict:
    if not isinstance(value, dict) or set(value) != set(QUESTION_SCHEMA["required"]):
        raise ControlError("invalid_clarification", "Worker did not provide the required clarification fields")
    options = value["options"]
    if (not isinstance(options, list) or not 2 <= len(options) <= 6
            or any(not isinstance(option, str) or not option.strip() or len(option) > 100 for option in options)):
        raise ControlError("invalid_clarification", "Provide two to six concise, explicit choices")
    options = [option.strip() for option in options]
    if len(options) != len({option.casefold() for option in options}):
        raise ControlError("invalid_clarification", "Clarification choices must be distinct")
    for key in ("question", "context", "recommendation", "consequence"):
        if not isinstance(value[key], str) or not value[key].strip() or len(value[key]) > 1000:
            raise ControlError("invalid_clarification", "Clarification text is missing or too long")
    if value["recommendation"].strip() not in options:
        raise ControlError("invalid_clarification", "Recommendation must be one of the worker's choices")
    try:
        for text in (*options, value["question"], value["context"], value["consequence"]):
            text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ControlError("invalid_clarification", "Clarification must contain valid UTF-8") from exc
    return {**value, "options": options}


def matching_choice(options: list[str], choice: object) -> str:
    if not isinstance(choice, str) or len(choice) > 100:
        raise ControlError("unrecognized_answer", "Select one of the listed choices explicitly")
    normalized = choice.strip().casefold()
    for option in options:
        if option.casefold() == normalized:
            return option
    raise ControlError("unrecognized_answer", "Select one of the listed choices explicitly")
