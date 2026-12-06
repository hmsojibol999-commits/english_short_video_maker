"""Curated content for WordClip Studio Phase 1 short learning modes.

This module is intentionally independent of the legacy photo-based bank.
Video text must be English-only. Bengali translations belong in app metadata,
not in rendered video content.
"""
from __future__ import annotations

import re
import string

LEVELS = ("A1", "A2", "B1")
MODES = {
    "grammar_quiz": "Grammar Quiz",
    "fix_mistake": "Fix the Mistake",
    "phrasal_verbs": "Phrasal Verbs",
    "prepositions": "Prepositions",
    "dialogue": "Daily Dialogue",
}
TEXT_ONLY_MODES = {"grammar_quiz", "fix_mistake", "dialogue"}
IMAGE_OPTIONAL_MODES = {"phrasal_verbs"}
IMAGE_REQUIRED_MODES = {"prepositions"}


# Grammar item:
# question, options (exactly 3), correct_index, rule, example.
_GRAMMAR = [
    {
        "id": "grammar_a1_present_simple_001",
        "level": "A1",
        "topic": "present_simple",
        "question": "She _____ to school every day.",
        "options": ["go", "goes", "going"],
        "correct_index": 1,
        "rule": "Use -s or -es with he, she, and it in the present simple.",
        "example": "He goes to work by bus.",
    },
    {
        "id": "grammar_a1_articles_001",
        "level": "A1",
        "topic": "articles",
        "question": "I saw _____ elephant at the zoo.",
        "options": ["a", "an", "the"],
        "correct_index": 1,
        "rule": "Use 'an' before a vowel sound.",
        "example": "She ate an apple.",
    },
    {
        "id": "grammar_a2_past_simple_001",
        "level": "A2",
        "topic": "past_simple",
        "question": "They _____ the match yesterday.",
        "options": ["win", "won", "winning"],
        "correct_index": 1,
        "rule": "Use the past form for a finished action in the past.",
        "example": "We visited our uncle last week.",
    },
]

# Common learner errors:
# wrong, correction, reason, example.
_MISTAKES = [
    {
        "id": "mistake_a1_be_001",
        "level": "A1",
        "topic": "be_verb",
        "wrong": "She are happy.",
        "correct": "She is happy.",
        "reason": "Use 'is' with he, she, and it.",
        "example": "He is ready.",
    },
    {
        "id": "mistake_a2_did_001",
        "level": "A2",
        "topic": "past_questions",
        "wrong": "Did you went there?",
        "correct": "Did you go there?",
        "reason": "After 'did', use the base form of the verb.",
        "example": "Did she call you?",
    },
    {
        "id": "mistake_b1_since_001",
        "level": "B1",
        "topic": "since_for",
        "wrong": "I have lived here since five years.",
        "correct": "I have lived here for five years.",
        "reason": "Use 'for' with a duration and 'since' with a starting point.",
        "example": "I have worked here since 2022.",
    },
]

# Phrasal verbs:
# verb, particle, meaning, two examples, optional image query.
_PHRASALS = [
    {
        "id": "phrasal_a2_wake_up_001",
        "level": "A2",
        "verb": "wake",
        "particle": "up",
        "meaning": "to stop sleeping",
        "examples": ["I wake up at seven.", "Please wake me up early."],
        "image_query": "person waking up in a bedroom",
    },
    {
        "id": "phrasal_a2_look_after_001",
        "level": "A2",
        "verb": "look",
        "particle": "after",
        "meaning": "to take care of someone or something",
        "examples": ["She looks after her brother.", "Can you look after my bag?"],
        "image_query": "person taking care of a child",
    },
    {
        "id": "phrasal_b1_find_out_001",
        "level": "B1",
        "verb": "find",
        "particle": "out",
        "meaning": "to discover information",
        "examples": ["I need to find out the truth.", "She found out about the meeting."],
        "image_query": "",
    },
]

# Prepositions:
# preposition, meaning, example, image query.
_PREPOSITIONS = [
    {
        "id": "preposition_a1_on_001",
        "level": "A1",
        "preposition": "on",
        "meaning": "touching and supported by a surface",
        "example": "The book is on the table.",
        "image_query": "book resting on a wooden table",
    },
    {
        "id": "preposition_a1_under_001",
        "level": "A1",
        "preposition": "under",
        "meaning": "below something",
        "example": "The cat is under the chair.",
        "image_query": "cat sitting under a chair",
    },
    {
        "id": "preposition_a2_between_001",
        "level": "A2",
        "preposition": "between",
        "meaning": "in the space separating two things",
        "example": "The bank is between the cafe and the hotel.",
        "image_query": "small shop between a cafe and a hotel",
    },
]

# Dialogue:
# scenario, location, turns, key phrase.
_DIALOGUES = [
    {
        "id": "dialogue_a1_cafe_001",
        "level": "A1",
        "scenario": "Ordering at a cafe",
        "location": "cafe",
        "turns": [
            {"speaker": "Customer", "text": "Can I have a cup of tea, please?"},
            {"speaker": "Staff", "text": "Of course. Anything else?"},
            {"speaker": "Customer", "text": "No, thank you."},
        ],
        "key_phrase": "Can I have ... please?",
    },
    {
        "id": "dialogue_a2_directions_001",
        "level": "A2",
        "scenario": "Asking for directions",
        "location": "street",
        "turns": [
            {"speaker": "Visitor", "text": "Excuse me, how do I get to the station?"},
            {"speaker": "Local", "text": "Go straight and turn left at the bank."},
            {"speaker": "Visitor", "text": "Thank you for your help."},
        ],
        "key_phrase": "How do I get to ...?",
    },
    {
        "id": "dialogue_b1_interview_001",
        "level": "B1",
        "scenario": "A job interview",
        "location": "office",
        "turns": [
            {"speaker": "Interviewer", "text": "Could you tell me about your experience?"},
            {"speaker": "Candidate", "text": "I have three years of experience in customer support."},
            {"speaker": "Interviewer", "text": "What are your main strengths?"},
            {"speaker": "Candidate", "text": "I communicate clearly and solve problems calmly."},
        ],
        "key_phrase": "Could you tell me about ...?",
    },
]

_BANKS = {
    "grammar_quiz": _GRAMMAR,
    "fix_mistake": _MISTAKES,
    "phrasal_verbs": _PHRASALS,
    "prepositions": _PREPOSITIONS,
    "dialogue": _DIALOGUES,
}


def modes() -> dict:
    return dict(MODES)


def mode_requires_images(mode: str) -> bool:
    return mode in IMAGE_REQUIRED_MODES


def mode_uses_optional_images(mode: str) -> bool:
    return mode in IMAGE_OPTIONAL_MODES


def mode_is_text_only(mode: str) -> bool:
    return mode in TEXT_ONLY_MODES


def _video_strings(item: dict):
    """Yield every string intended to appear in the rendered video."""
    for key in ("question", "rule", "example", "wrong", "correct", "reason",
                "meaning", "verb", "particle", "preposition", "scenario",
                "key_phrase"):
        value = item.get(key)
        if isinstance(value, str) and value:
            yield value
    for value in item.get("options", []):
        yield value
    for value in item.get("examples", []):
        yield value
    for turn in item.get("turns", []):
        yield turn["speaker"]
        yield turn["text"]


def validate_item(mode: str, item: dict) -> list[str]:
    errors = []
    if mode not in MODES:
        return [f"Unknown mode: {mode}"]

    if not item.get("id") or not re.fullmatch(r"[a-z0-9_]+", item["id"]):
        errors.append("Missing or invalid stable ID")
    if item.get("level") not in LEVELS:
        errors.append("Invalid CEFR level")

    if mode == "grammar_quiz":
        if not item.get("question"):
            errors.append("Missing question")
        if len(item.get("options", [])) != 3:
            errors.append("Grammar quiz must have exactly 3 options")
        if item.get("correct_index") not in (0, 1, 2):
            errors.append("correct_index must select exactly one option")
        if not item.get("rule") or not item.get("example"):
            errors.append("Missing grammar rule or example")

    elif mode == "fix_mistake":
        for key in ("wrong", "correct", "reason", "example"):
            if not item.get(key):
                errors.append(f"Missing {key}")

    elif mode == "phrasal_verbs":
        if not item.get("verb") or not item.get("particle") or not item.get("meaning"):
            errors.append("Missing phrasal verb fields")
        if len(item.get("examples", [])) != 2:
            errors.append("Phrasal verb must have exactly 2 examples")

    elif mode == "prepositions":
        for key in ("preposition", "meaning", "example", "image_query"):
            if not item.get(key):
                errors.append(f"Missing {key}")

    elif mode == "dialogue":
        if not item.get("scenario") or not item.get("key_phrase"):
            errors.append("Missing dialogue scenario or key phrase")
        turns = item.get("turns", [])
        if len(turns) < 2:
            errors.append("Dialogue must have at least 2 turns")
        for turn in turns:
            if not turn.get("speaker") or not turn.get("text"):
                errors.append("Dialogue turn is missing speaker or text")
                break

    for value in _video_strings(item):
        if not value.isascii():
            errors.append("Video text must contain ASCII English characters only")
            break

    return errors


def items_for(mode: str, level: str = "mixed", category: str | None = None) -> list[dict]:
    mode = (mode or "").strip().lower()
    level = (level or "mixed").strip().upper()
    if mode not in _BANKS:
        raise ValueError(f"Unknown short video mode: {mode}")
    if level not in ("MIXED", "ALL", "") and level not in LEVELS:
        raise ValueError(f"Unknown CEFR level: {level}")

    items = _BANKS[mode]
    selected = []
    for original in items:
        if level not in ("MIXED", "ALL", "") and original["level"] != level:
            continue
        item = dict(original)
        if category and item.get("topic") != category:
            continue

        item["mode"] = mode
        item["type"] = mode
        item["category"] = item.get("topic", mode)
        item["search_query"] = item.get("image_query", "")
        item["image_check"] = ""
        item["bengali_meaning"] = ""

        if mode == "grammar_quiz":
            item["word"] = item["question"]
            item["answer"] = item["options"][item["correct_index"]]
            item["label"] = item["answer"]
        elif mode == "fix_mistake":
            item["word"] = item["wrong"]
            item["question"] = "Find the mistake:"
            item["answer"] = item["correct"]
            item["label"] = item["correct"]
        elif mode == "phrasal_verbs":
            item["word"] = item["verb"] + " " + item["particle"]
            item["question"] = "What does this phrasal verb mean?"
            item["answer"] = item["meaning"]
            item["label"] = item["word"]
        elif mode == "prepositions":
            item["word"] = item["preposition"]
            item["question"] = "Choose the correct preposition:"
            item["answer"] = item["preposition"]
            item["label"] = item["preposition"]
        else:
            item["word"] = item["scenario"]
            item["question"] = item["scenario"]
            item["answer"] = " ".join(turn["text"] for turn in item["turns"])
            item["label"] = item["scenario"]

        item["slow_text"] = item["word"]
        item["spelling"] = item["word"]
        selected.append(item)

    return selected


def validate_bank() -> list[str]:
    errors = []
    for mode, items in _BANKS.items():
        seen = set()
        for item in items:
            if item["id"] in seen:
                errors.append(f"{mode}: duplicate ID {item['id']}")
            seen.add(item["id"])
            errors.extend(
                f"{mode}/{item.get('id', '?')}: {error}"
                for error in validate_item(mode, item)
            )
    return errors




# ============================================================
# Phase 1 content expansion (10 new items per mode)
# ============================================================

_GRAMMAR.extend([
    {"id": "grammar_a1_present_cont_001", "level": "A1", "topic": "present_continuous",
     "question": "Look! The baby _____ .",
     "options": ["sleep", "sleeps", "is sleeping"], "correct_index": 2,
     "rule": "Use am/is/are + verb-ing for actions happening now.",
     "example": "She is cooking dinner right now."},
    {"id": "grammar_a1_plural_001", "level": "A1", "topic": "plurals",
     "question": "There are two _____ on the table.",
     "options": ["box", "boxs", "boxes"], "correct_index": 2,
     "rule": "Add -es to words ending in -s, -x, -z, -ch, or -sh.",
     "example": "We bought three watches for the event."},
    {"id": "grammar_a2_comparative_001", "level": "A2", "topic": "comparatives",
     "question": "My brother is _____ than me.",
     "options": ["tall", "taller", "tallest"], "correct_index": 1,
     "rule": "Add -er to short adjectives when comparing two things.",
     "example": "This road is shorter than the other one."},
    {"id": "grammar_a2_going_to_001", "level": "A2", "topic": "future_plans",
     "question": "I _____ visit my grandmother this weekend.",
     "options": ["go to", "am going to", "will to"], "correct_index": 1,
     "rule": "Use am/is/are + going to + base verb for plans.",
     "example": "They are going to move to a new flat."},
    {"id": "grammar_a2_some_any_001", "level": "A2", "topic": "quantifiers",
     "question": "We do not have _____ milk left in the fridge.",
     "options": ["some", "any", "a"], "correct_index": 1,
     "rule": "Use 'any' in negative sentences and questions.",
     "example": "I did not see any birds in the garden."},
    {"id": "grammar_b1_present_perfect_001", "level": "B1", "topic": "present_perfect",
     "question": "I _____ in this city for ten years.",
     "options": ["live", "am living", "have lived"], "correct_index": 2,
     "rule": "Use have/has + past participle for experiences up to now.",
     "example": "She has worked here since 2020."},
    {"id": "grammar_b1_conditional_001", "level": "B1", "topic": "conditionals",
     "question": "If I had more time, I _____ learn the guitar.",
     "options": ["will", "would", "would have"], "correct_index": 1,
     "rule": "Use would + base verb for imaginary present situations.",
     "example": "If we lived closer, we would visit more often."},
    {"id": "grammar_b1_passive_001", "level": "B1", "topic": "passive",
     "question": "The bridge _____ in 1990.",
     "options": ["built", "was built", "is building"], "correct_index": 1,
     "rule": "Use was/were + past participle for past passive actions.",
     "example": "The letter was written by my grandfather."},
    {"id": "grammar_a1_demonstratives_001", "level": "A1", "topic": "demonstratives",
     "question": "_____ book in my hand is very heavy.",
     "options": ["This", "These", "Those"], "correct_index": 0,
     "rule": "Use 'this' for one thing that is close to you.",
     "example": "This umbrella belongs to my sister."},
    {"id": "grammar_a2_should_001", "level": "A2", "topic": "modals",
     "question": "You look tired. You _____ take a break.",
     "options": ["should", "shouldn't", "are"], "correct_index": 0,
     "rule": "Use should + base verb to give advice.",
     "example": "You should drink more water every day."},
])

_MISTAKES.extend([
    {"id": "mistake_a1_goes_001", "level": "A1", "topic": "present_simple",
     "wrong": "She go to school every day.",
     "correct": "She goes to school every day.",
     "reason": "Add -s to the verb with he, she, and it.",
     "example": "My brother goes to work by car."},
    {"id": "mistake_a1_age_001", "level": "A1", "topic": "be_verb",
     "wrong": "I have twenty years old.",
     "correct": "I am twenty years old.",
     "reason": "Use 'am' with age, not 'have'.",
     "example": "My sister is eighteen years old."},
    {"id": "mistake_a2_doesnt_001", "level": "A2", "topic": "present_simple",
     "wrong": "He don't like coffee.",
     "correct": "He doesn't like coffee.",
     "reason": "Use 'doesn't' with he, she, and it.",
     "example": "She doesn't eat meat."},
    {"id": "mistake_a2_agree_001", "level": "A2", "topic": "verbs_without_be",
     "wrong": "I'm agree with you.",
     "correct": "I agree with you.",
     "reason": "Use 'agree' as a verb without 'am'.",
     "example": "We agree with the plan."},
    {"id": "mistake_a2_didnt_go_001", "level": "A2", "topic": "past_simple",
     "wrong": "I didn't went to the party.",
     "correct": "I didn't go to the party.",
     "reason": "Use the base form after 'didn't'.",
     "example": "She didn't call me last night."},
    {"id": "mistake_b1_suggest_001", "level": "B1", "topic": "verb_patterns",
     "wrong": "She suggested me to try again.",
     "correct": "She suggested that I try again.",
     "reason": "Use 'suggest + that + subject' or 'suggest + -ing'.",
     "example": "He suggested that we leave early."},
    {"id": "mistake_b1_look_forward_001", "level": "B1", "topic": "gerunds",
     "wrong": "I look forward to meet you.",
     "correct": "I look forward to meeting you.",
     "reason": "Use -ing after 'look forward to'.",
     "example": "We look forward to hearing from you."},
    {"id": "mistake_b1_despite_001", "level": "B1", "topic": "prepositions",
     "wrong": "Despite of the rain, we went out.",
     "correct": "Despite the rain, we went out.",
     "reason": "Use 'despite' without 'of'.",
     "example": "Despite the delay, we arrived on time."},
    {"id": "mistake_a2_since_001", "level": "A2", "topic": "since_for",
     "wrong": "I am living here since 2018.",
     "correct": "I have lived here since 2018.",
     "reason": "Use the present perfect with 'since' for actions that continue.",
     "example": "He has worked there since last year."},
    {"id": "mistake_a2_easier_001", "level": "A2", "topic": "comparatives",
     "wrong": "This exercise is more easier than the last one.",
     "correct": "This exercise is easier than the last one.",
     "reason": "Do not use 'more' with short adjectives that already take -er.",
     "example": "The new phone is faster than the old one."},
])

_PHRASALS.extend([
    {"id": "phrasal_a2_give_up_001", "level": "A2", "topic": "separable",
     "verb": "give", "particle": "up",
     "meaning": "to stop trying or stop doing something",
     "examples": ["Don't give up on your dreams.", "He gave up smoking last year."],
     "image_query": "person running a race"},
    {"id": "phrasal_a1_turn_on_001", "level": "A1", "topic": "separable",
     "verb": "turn", "particle": "on",
     "meaning": "to start a machine or light",
     "examples": ["Please turn on the lights.", "Can you turn on the fan?"],
     "image_query": "hand pressing a light switch"},
    {"id": "phrasal_a1_turn_off_001", "level": "A1", "topic": "separable",
     "verb": "turn", "particle": "off",
     "meaning": "to stop a machine or light",
     "examples": ["Turn off the TV before you leave.", "She turned off her phone."],
     "image_query": "person switching off a lamp"},
    {"id": "phrasal_a2_pick_up_001", "level": "A2", "topic": "separable",
     "verb": "pick", "particle": "up",
     "meaning": "to collect someone or something, or to lift something",
     "examples": ["I will pick you up at eight.", "She picked up the phone quickly."],
     "image_query": "person picking up a bag"},
    {"id": "phrasal_b1_put_off_001", "level": "B1", "topic": "separable",
     "verb": "put", "particle": "off",
     "meaning": "to delay something",
     "examples": ["They put off the meeting until Friday.", "Stop putting off your homework."],
     "image_query": "calendar with a postponed date"},
    {"id": "phrasal_b1_run_into_001", "level": "B1", "topic": "inseparable",
     "verb": "run", "particle": "into",
     "meaning": "to meet someone unexpectedly",
     "examples": ["I ran into an old friend at the market.", "She ran into her teacher at the library."],
     "image_query": "two people meeting on a street"},
    {"id": "phrasal_a2_take_off_001", "level": "A2", "topic": "separable",
     "verb": "take", "particle": "off",
     "meaning": "to remove clothes or to leave the ground",
     "examples": ["Take off your shoes before entering.", "The plane took off on time."],
     "image_query": "airplane taking off from a runway"},
    {"id": "phrasal_a1_get_up_001", "level": "A1", "topic": "inseparable",
     "verb": "get", "particle": "up",
     "meaning": "to rise from bed",
     "examples": ["I get up at six every morning.", "She got up early to catch the bus."],
     "image_query": "alarm clock in the morning"},
    {"id": "phrasal_a1_come_back_001", "level": "A1", "topic": "inseparable",
     "verb": "come", "particle": "back",
     "meaning": "to return to a place",
     "examples": ["Please come back before dark.", "He came back from the trip yesterday."],
     "image_query": "person walking into a house"},
    {"id": "phrasal_a1_look_for_001", "level": "A1", "topic": "inseparable",
     "verb": "look", "particle": "for",
     "meaning": "to try to find something",
     "examples": ["I am looking for my keys.", "She looked for a new job for months."],
     "image_query": "person searching for lost keys"},
])

_PREPOSITIONS.extend([
    {"id": "preposition_a1_in_001", "level": "A1", "topic": "place",
     "preposition": "in", "meaning": "inside something or a place",
     "example": "The keys are in my bag.",
     "image_query": "keys inside an open handbag"},
    {"id": "preposition_a1_behind_001", "level": "A1", "topic": "place",
     "preposition": "behind", "meaning": "at the back of something",
     "example": "The cat is hiding behind the curtain.",
     "image_query": "cat peeking from behind a curtain"},
    {"id": "preposition_a1_beside_001", "level": "A1", "topic": "place",
     "preposition": "beside", "meaning": "next to someone or something",
     "example": "She sat beside me on the bus.",
     "image_query": "two people sitting next to each other"},
    {"id": "preposition_a2_above_001", "level": "A2", "topic": "place",
     "preposition": "above", "meaning": "at a higher position than something",
     "example": "A lamp hangs above the dinner table.",
     "image_query": "lamp hanging over a dining table"},
    {"id": "preposition_a2_below_001", "level": "A2", "topic": "place",
     "preposition": "below", "meaning": "at a lower position than something",
     "example": "The number is printed below the barcode.",
     "image_query": "product label showing number below barcode"},
    {"id": "preposition_a1_near_001", "level": "A1", "topic": "place",
     "preposition": "near", "meaning": "close to someone or something",
     "example": "The school is near my house.",
     "image_query": "school building close to houses"},
    {"id": "preposition_a1_next_to_001", "level": "A1", "topic": "place",
     "preposition": "next to", "meaning": "immediately beside something",
     "example": "The bank is next to the post office.",
     "image_query": "two shops standing side by side"},
    {"id": "preposition_a1_at_place_001", "level": "A1", "topic": "place",
     "preposition": "at", "meaning": "in a particular place or position",
     "example": "She is waiting at the bus stop.",
     "image_query": "person standing at a bus stop"},
    {"id": "preposition_a2_through_001", "level": "A2", "topic": "movement",
     "preposition": "through", "meaning": "from one side of something to the other",
     "example": "The dog ran through the open gate.",
     "image_query": "dog running through a garden gate"},
    {"id": "preposition_a2_across_001", "level": "A2", "topic": "movement",
     "preposition": "across", "meaning": "from one side to the other side",
     "example": "We walked across the bridge.",
     "image_query": "people walking across a wooden bridge"},
])

_DIALOGUES.extend([
    {"id": "dialogue_a1_restaurant_001", "level": "A1", "topic": "restaurant",
     "scenario": "Ordering food at a restaurant", "location": "restaurant",
     "turns": [
         {"speaker": "Waiter", "text": "Welcome. Are you ready to order?"},
         {"speaker": "Customer", "text": "Yes, I would like the chicken, please."},
         {"speaker": "Waiter", "text": "Anything to drink?"},
         {"speaker": "Customer", "text": "Just water, thank you."}],
     "key_phrase": "I would like ..., please."},
    {"id": "dialogue_a1_shopping_001", "level": "A1", "topic": "shopping",
     "scenario": "Buying a shirt in a shop", "location": "clothing shop",
     "turns": [
         {"speaker": "Staff", "text": "Can I help you?"},
         {"speaker": "Customer", "text": "Yes, do you have this shirt in blue?"},
         {"speaker": "Staff", "text": "Let me check. What size do you need?"},
         {"speaker": "Customer", "text": "Medium, please."}],
     "key_phrase": "Do you have ... ?"},
    {"id": "dialogue_a2_interview_001", "level": "A2", "topic": "work",
     "scenario": "A first job interview", "location": "office",
     "turns": [
         {"speaker": "Manager", "text": "Tell me a little about yourself."},
         {"speaker": "Applicant", "text": "I just finished my studies in business."},
         {"speaker": "Manager", "text": "Why do you want this job?"},
         {"speaker": "Applicant", "text": "I enjoy working with people and learning new skills."}],
     "key_phrase": "I enjoy ... ."},
    {"id": "dialogue_a2_directions_museum_001", "level": "A2", "topic": "travel",
     "scenario": "Asking for directions to the museum", "location": "street",
     "turns": [
         {"speaker": "Visitor", "text": "Excuse me, how do I get to the museum?"},
         {"speaker": "Local", "text": "Go straight and turn right at the traffic lights."},
         {"speaker": "Visitor", "text": "Is it far from here?"},
         {"speaker": "Local", "text": "No, about five minutes on foot."}],
     "key_phrase": "How do I get to ... ?"},
    {"id": "dialogue_a2_meeting_001", "level": "A2", "topic": "social",
     "scenario": "Meeting a new colleague", "location": "office",
     "turns": [
         {"speaker": "Anna", "text": "Hi, I am Anna. I just joined the team."},
         {"speaker": "Ben", "text": "Nice to meet you, Anna. I am Ben."},
         {"speaker": "Anna", "text": "Nice to meet you too. How long have you worked here?"},
         {"speaker": "Ben", "text": "About three years now."}],
     "key_phrase": "Nice to meet you."},
    {"id": "dialogue_a2_doctor_001", "level": "A2", "topic": "health",
     "scenario": "A visit to the doctor", "location": "clinic",
     "turns": [
         {"speaker": "Doctor", "text": "What seems to be the problem?"},
         {"speaker": "Patient", "text": "I have a sore throat and a headache."},
         {"speaker": "Doctor", "text": "How long have you had these symptoms?"},
         {"speaker": "Patient", "text": "Since yesterday morning."}],
     "key_phrase": "I have a ... ."},
    {"id": "dialogue_a1_phone_001", "level": "A1", "topic": "phone",
     "scenario": "A short phone call with a friend", "location": "home",
     "turns": [
         {"speaker": "Sam", "text": "Hello, this is Sam speaking."},
         {"speaker": "Mia", "text": "Hi Sam, it is Mia. Are you free tonight?"},
         {"speaker": "Sam", "text": "Yes, I am. What do you have in mind?"},
         {"speaker": "Mia", "text": "How about dinner at seven?"}],
     "key_phrase": "This is ... speaking."},
    {"id": "dialogue_b1_weekend_001", "level": "B1", "topic": "plans",
     "scenario": "Talking about weekend plans", "location": "office kitchen",
     "turns": [
         {"speaker": "Nina", "text": "Do you have any plans for the weekend?"},
         {"speaker": "Tom", "text": "I am thinking of going hiking if the weather is good."},
         {"speaker": "Nina", "text": "That sounds great. Would you mind if I joined you?"},
         {"speaker": "Tom", "text": "Not at all. The more, the merrier."}],
     "key_phrase": "Would you mind if I ... ?"},
    {"id": "dialogue_a2_hotel_001", "level": "A2", "topic": "travel",
     "scenario": "Checking into a hotel", "location": "hotel lobby",
     "turns": [
         {"speaker": "Receptionist", "text": "Good evening. Do you have a reservation?"},
         {"speaker": "Guest", "text": "Yes, under the name Chen."},
         {"speaker": "Receptionist", "text": "Could I see your passport, please?"},
         {"speaker": "Guest", "text": "Here you are."}],
     "key_phrase": "I have a reservation under ... ."},
    {"id": "dialogue_a2_time_001", "level": "A2", "topic": "daily",
     "scenario": "Asking a stranger for the time", "location": "train station",
     "turns": [
         {"speaker": "Traveler", "text": "Excuse me, could you tell me the time?"},
         {"speaker": "Stranger", "text": "It is half past three."},
         {"speaker": "Traveler", "text": "Thank you. Do you know when the next train leaves?"},
         {"speaker": "Stranger", "text": "In about ten minutes, on platform two."}],
     "key_phrase": "Could you tell me ... ?"},
])



if __name__ == "__main__":
    problems = validate_bank()
    if problems:
        print("SHORT_MODE_BANK_FAILED")
        for problem in problems:
            print(problem)
        raise SystemExit(1)

    print("SHORT_MODE_BANK_OK")
    for mode, items in _BANKS.items():
        print(f"{mode}: {len(items)} starter items")
