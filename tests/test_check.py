from dataclasses import replace

import numpy as np
import pytest

from app.agent import MAX_REFUSALS, Receptionist, Strategy, says_yes, spoken, spoken_visit
from app.audio import LINE_RATE, phone_line, room_noise
from app.call import drug_error, outcome
from app.caller import BOOKING, KIND, OPENING, REPEAT, YES, Caller, patients, wrong_fields
from app.clinic import Clinic, differences, plain
from app.drugs import DRUG_LIST, NOT_LISTED, TEST_DRUGS, match
from app.letters import NAMES, WORDS, read_names, read_words, spell
from app.sound import best_likeness, key

TRUTH = patients()[0]  # losartán 50
READ_BACK = f"Le leo los datos: {spoken_visit(TRUTH)}. ¿Es correcto?"


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    clinic = Clinic(tmp_path_factory.mktemp("pg") / "data")
    yield clinic
    clinic.close()


@pytest.fixture
def clinic(server):
    server.reset()
    return server


# The records


def test_records_are_compared_with_the_truth(clinic):
    assert differences(TRUTH, clinic.visits()) == ["visits: expected 1, saved 0"]
    assert clinic.book(replace(TRUTH, medication="Losartan")) is None
    assert differences(TRUTH, clinic.visits()) == []
    assert differences(replace(TRUTH, dose_mg=100), clinic.visits()) == [
        "dose_mg: expected 100, saved 50"
    ]


@pytest.mark.parametrize(
    "change",
    [
        {"starts_at": "2027-01-12 09:00"},
        {"starts_at": "mañana 09:30"},
        {"phone": "310555016"},
        {"dose_mg": 0},
    ],
)
def test_clinic_rejects_bad_visits(clinic, change):
    assert clinic.book(replace(TRUTH, **change))
    assert clinic.visits() == []


def test_a_slot_is_booked_once(clinic):
    assert clinic.book(TRUTH) is None
    assert clinic.book(replace(TRUTH, patient="Otra Persona"))
    assert len(clinic.visits()) == 1


# The strategies


def test_without_read_back_it_saves_at_once(clinic):
    Receptionist(clinic, Strategy.SAVE).request(TRUTH)
    assert clinic.visits() == [TRUTH]


def test_read_back_needs_a_yes_to_the_same_data(clinic):
    agent = Receptionist(clinic, Strategy.READ_BACK)
    agent.request(TRUTH)
    agent.request(TRUTH)  # the model repeats itself without waiting for the caller
    assert clinic.visits() == []
    agent.caller_said("No, cincuenta.")
    agent.caller_said("Sí, claro.")  # answers something else: nothing is waiting for a yes
    assert clinic.visits() == []
    assert TRUTH.phone in agent.request(TRUTH).text
    agent.caller_said("Sí, todo está correcto.")
    assert clinic.visits() == [TRUTH]


@pytest.mark.parametrize(
    "strategy", [Strategy.READ_BACK, Strategy.LIST_READ_BACK, Strategy.LIST_OR_SPELL]
)
def test_after_two_refusals_a_person_takes_the_call(clinic, strategy):
    """Happened in a real run: the caller said no and the same mistake was heard again."""
    agent = Receptionist(clinic, strategy)
    for _ in range(MAX_REFUSALS):
        assert not agent.handed_off
        agent.request(TRUTH)
        agent.caller_said("No, tomo los hartan de 50 miligramos.")
    assert agent.handed_off
    agent.request(TRUTH)
    agent.caller_said("Sí.")
    assert clinic.visits() == []


def test_spelling_replaces_the_misheard_drug(clinic):
    agent = Receptionist(clinic, Strategy.SPELL)
    assert "deletrea" in agent.request(replace(TRUTH, medication="artán")).text
    assert "medicamento losartan" in agent.caller_said(spell("losartán")).text
    agent.caller_said("Sí.")
    assert differences(TRUTH, clinic.visits()) == []


def test_unclear_spelling_ends_with_a_person(clinic):
    agent = Receptionist(clinic, Strategy.SPELL)
    agent.request(TRUTH)
    assert "deletrea" in agent.caller_said("¡Suscríbete!").text
    agent.caller_said("")
    assert agent.handed_off and clinic.visits() == []


def test_the_list_repairs_a_misheard_drug_from_what_was_heard(clinic):
    agent = Receptionist(clinic, Strategy.LIST)
    agent.caller_said("Tomo los hartan de 50 miligramos.")
    agent.request(replace(TRUTH, medication="artán"))
    assert differences(TRUTH, clinic.visits()) == []


def test_a_drug_outside_the_list_goes_to_a_person(clinic):
    agent = Receptionist(clinic, Strategy.LIST)
    agent.caller_said("Tomo metimasol de 5 miligramos.")
    agent.request(replace(TRUTH, medication="metimasol"))
    assert agent.handed_off and clinic.visits() == []


def test_a_drug_on_the_list_is_not_spelled(clinic):
    agent = Receptionist(clinic, Strategy.LIST_OR_SPELL)
    agent.caller_said("Tomo los hartan de 50 miligramos.")
    assert "medicamento losartán" in agent.request(replace(TRUTH, medication="artán")).text
    assert clinic.visits() == []
    agent.caller_said("Sí.")
    assert differences(TRUTH, clinic.visits()) == []


def test_a_drug_outside_the_list_is_spelled_and_read_back(clinic):
    truth = replace(TRUTH, medication="metimazol", dose_mg=5)
    agent = Receptionist(clinic, Strategy.LIST_OR_SPELL)
    agent.caller_said("Tomo metimasol de 5 miligramos.")
    assert "deletrea" in agent.request(replace(truth, medication="metimasol")).text
    assert "medicamento metimazol" in agent.caller_said(spell("metimazol")).text
    assert clinic.visits() == [] and not agent.handed_off
    agent.caller_said("Sí.")
    assert differences(truth, clinic.visits()) == []


def test_a_refused_spelling_is_asked_again(clinic):
    """The letters that were heard before must not match a drug of the list."""
    truth = replace(TRUTH, medication="metimazol", dose_mg=5)
    agent = Receptionist(clinic, Strategy.LIST_OR_SPELL)
    agent.request(truth)
    agent.caller_said("María, Elena, Tomás, Irene.")
    agent.caller_said("No. Tomo metimasol de 5 miligramos.")
    assert "deletrea" in agent.request(replace(truth, medication="metimasol")).text


def test_a_visit_that_the_clinic_keeps_rejecting_goes_to_a_person(clinic):
    """Happened in a pilot: the model understood 10:15 as 10:04 and asked for ever."""
    agent = Receptionist(clinic, Strategy.SAVE)
    visit = replace(TRUTH, starts_at="2027-01-13 10:04")
    reply = agent.request(visit)
    assert "10:15" in reply.text and not reply.to_caller
    agent.request(visit)
    assert not agent.handed_off
    agent.request(visit)
    assert agent.handed_off and clinic.visits() == []


# Sounds, the list and the letters


def test_key_ignores_spelling_but_not_sounds():
    assert key("los hartán") == key("losartán")
    assert key("la mibudina") == key("lamivudina")
    assert key("artán") != key("losartán")
    assert key("metimazol") != key("metamizol")


def test_the_list_never_changes_a_drug_that_was_heard_well():
    for drug in DRUG_LIST:
        assert match(f"Tomo {drug}, de 50 miligramos.") == drug
    for drug in NOT_LISTED:
        assert match(f"Tomo {drug}, de 50 miligramos.") is None


def test_the_other_lines_of_the_script_do_not_sound_like_a_drug():
    for truth in patients():
        caller = Caller(truth)
        lines = [caller._line(name) for name in ("date", "phone", "patient")]
        lines += [spell(truth.medication), OPENING, YES, REPEAT, KIND, BOOKING]
        assert [match(line) for line in lines] == [None] * len(lines)


@pytest.mark.parametrize("drug", TEST_DRUGS)
def test_spelling_goes_both_ways(drug):
    assert read_words(spell(drug)) == plain(drug)
    assert read_names(spell(drug, NAMES)) == plain(drug)


def test_spelling_survives_small_hearing_errors():
    assert read_words("Luis, Oscar, Copia, Ana, Rosa, Tomás, Ana, Natalia.") == "losartan"
    assert len(set(WORDS.values())) == 26


# The patient


@pytest.mark.parametrize("truth", patients(), ids=lambda t: t.medication)
def test_patient_agrees_only_with_what_sounds_right(truth):
    def heard(**change):
        return f"Le leo los datos: {spoken_visit(replace(truth, **change))}. ¿Es correcto?"

    assert wrong_fields(heard(), truth) == []
    assert wrong_fields(heard(dose_mg=truth.dose_mg * 10), truth) == ["medication"]
    assert wrong_fields(heard(phone="3105550199"), truth) == ["phone"]
    assert wrong_fields(heard(starts_at="2027-01-15 07:20"), truth) == ["date"]
    for other in TEST_DRUGS:
        if other != truth.medication:
            assert wrong_fields(heard(medication=other), truth) == ["medication"]


def test_patient_cannot_hear_a_spelling_mistake():
    heard = READ_BACK.replace("losartán", "los hartan")
    assert Caller(TRUTH, said=[OPENING]).reply(heard) == YES
    assert Caller(TRUTH, said=[OPENING]).reply(READ_BACK.replace("los", "")).startswith("No. Tomo")


def test_patient_follows_the_conversation():
    caller = Caller(TRUTH)
    assert caller.reply("Buenos días") == OPENING
    assert "Luis, Óscar" in caller.reply("¿Me puede deletrear el medicamento?")
    assert "Luis, Óscar" in caller.reply("me delestrea el medicamento con palabras")
    question = "La cita es para el jueves 21 de enero a las 4 de la tarde. Es 16.00 o 16.30."
    assert "en punto" not in caller.reply(question)
    assert "en punto" in caller.reply(question)
    assert caller.reply("Su cita quedó guardada. Hasta luego.") is None


@pytest.mark.parametrize(
    ("heard", "start"),
    [
        ("Buenos días, Marta. ¿Qué tipo de cita necesita?", KIND),
        ("Clínica San Rafael, buenos días. ¿Qué tipo de cita necesita?", KIND),
        ("¿Podría especificar qué tipo de lista necesita?", KIND),
        ("Clínica San Rafael, buenos días. ¿En qué le puedo ayudar?", BOOKING),
        ("Lo siento, no puedo dar listas. ¿Qué otro servicio necesita?", BOOKING),
        ("Buenos días, habla Marta Rojas, necesito unas listas.", BOOKING),
    ],
)
def test_patient_answers_outside_the_script_with_a_new_fact(heard, start):
    """Sentences from real calls: the patient asked to repeat them until the time ran out."""
    caller = Caller(TRUTH, said=[OPENING])
    replies = [caller.reply(heard) for _ in range(4)]
    assert all(r.startswith(start) for r in replies)
    assert "Para el martes" in replies[0]
    assert "Mi teléfono" in replies[1]
    assert "Tomo losartán" in replies[2]
    assert all(a != b for a, b in zip(replies, replies[1:], strict=False))


def test_patient_says_it_again_when_the_agent_did_not_understand():
    heard = "Disculpe, no entiendo bien. Puede repetir, por favor."
    caller = Caller(TRUTH, said=[OPENING])
    assert caller.reply(heard) == OPENING
    assert caller.reply(heard).startswith("Para el")
    assert caller.reply("¿Me repite su teléfono?").startswith("Mi teléfono")


@pytest.mark.parametrize(
    "heard",
    [
        "La dosis de losartán es de 50 miligramos, correcto, Marta.",
        "¿Cuál es el medicamento correcto que toma, Marta?",
        "Ha habido un error en el nombre del medicamento. Por favor, repita el nombre correcto.",
    ],
)
def test_patient_answers_a_question_about_one_fact_with_that_fact(heard):
    """Found in the pilot: it repeated the whole visit, and a name was heard wrong."""
    assert Caller(TRUTH, said=[OPENING]).reply(heard) == "Tomo losartán, de 50 miligramos."


def test_patient_asks_to_repeat_only_once():
    caller = Caller(TRUTH, said=[OPENING])
    assert caller.reply("Gracias.") == REPEAT
    assert caller.reply("Gracias.") != REPEAT


# The line, the words and the result


def test_phone_line_keeps_the_call_band_and_adds_the_requested_noise():
    t = np.arange(LINE_RATE) / LINE_RATE
    low, voice = (8000 * np.sin(2 * np.pi * f * t) for f in (100, 1000))
    assert np.abs(phone_line(low.astype(np.int16))).max() < 100
    clean = phone_line(voice.astype(np.int16))
    assert np.std(clean) == pytest.approx(np.std(voice), rel=0.05)
    noise = room_noise(voice.astype(np.int16), 5, voice.size)
    assert 20 * np.log10(np.std(voice) / np.std(noise)) == pytest.approx(5, abs=0.5)
    noisy = phone_line(voice.astype(np.int16), noise)
    assert np.std(noisy.astype(float) - clean) > 2 * np.std(clean - voice)


def test_phone_numbers_are_dictated_in_groups():
    assert spoken("al 3105550167.") == "al tres uno cero, cinco cinco cinco, cero uno, seis siete."


@pytest.mark.parametrize(
    ("text", "yes"),
    [("Sí, todo está correcto.", True), ("No, no es correcto.", False), ("¿Cómo?", False)],
)
def test_says_yes(text, yes):
    assert says_yes(text) is yes


@pytest.mark.parametrize(
    ("saved", "error"),
    [
        ("Losartan", None),
        ("los hartán", "misspelled"),
        ("artán", "not a drug"),
        ("valsartán", "another real drug"),
    ],
)
def test_drug_errors(saved, error):
    assert drug_error("losartán", saved) == error


@pytest.mark.parametrize(
    ("saved", "handed_off", "error", "expected"),
    [
        ({}, False, None, "correct"),
        ({"medication": "losarthan"}, False, None, "misspelled drug saved"),
        ({"medication": "losarthan", "dose_mg": 5}, False, None, "wrong data saved"),
        ({"dose_mg": 5}, False, "too long", "wrong data saved"),
        (None, True, None, "handed off"),
        (None, False, None, "nothing saved"),
        (None, False, "too long", "unfinished"),
    ],
)
def test_outcome(saved, handed_off, error, expected):
    records = [] if saved is None else [replace(TRUTH, **saved)]
    assert outcome(TRUTH, records, handed_off, error) == expected


def test_threshold_separates_the_test_drugs():
    for a in TEST_DRUGS:
        for b in TEST_DRUGS:
            assert a == b or best_likeness(a, b) < 0.8
