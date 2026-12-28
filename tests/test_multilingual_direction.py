"""Localized lesson scripts and teacher-visible text share the same word cues."""

import json

import httpx
import pytest

from chalk import direction, sarvam, voiceover
from chalk.brief import contains_name, diagram_guidance, subject_rules, visual_key
from chalk.grounding import _label_targets
from chalk.languages import LANGUAGES
from chalk.lesson import LessonRequest
from chalk.planning import director_inputs, normalize_plan


@pytest.mark.parametrize(
    "code,title,phrase,ending,label",
    [
        ("hi-IN", "गिरती हुई गेंद", "गेंद कहाँ जाएगी?", "धरती इसे नीचे खींचती है।", "धरती"),
        ("bn-IN", "বলের গতি", "বলটি কোথায় যাবে?", "পৃথিবী একে নিচের দিকে টানে।", "পৃথিবী"),
        ("mr-IN", "चेंडूची गती", "चेंडू कुठे जाईल?", "पृथ्वी त्याला खाली खेचते.", "पृथ्वी"),
        ("ta-IN", "பந்தின் இயக்கம்", "பந்து எங்கே செல்லும்?", "பூமி அதை கீழே இழுக்கிறது.", "பூமி"),
        ("te-IN", "బంతి కదలిక", "బంతి ఎక్కడికి వెళ్తుంది?", "భూమి దానిని కిందికి లాగుతుంది.", "భూమి"),
        ("gu-IN", "દડાની ગતિ", "દડો ક્યાં જશે?", "પૃથ્વી તેને નીચે ખેંચે છે.", "પૃથ્વી"),
        ("kn-IN", "ಚೆಂಡಿನ ಚಲನೆ", "ಚೆಂಡು ಎಲ್ಲಿಗೆ ಹೋಗುತ್ತದೆ?", "ಭೂಮಿ ಅದನ್ನು ಕೆಳಗೆ ಎಳೆಯುತ್ತದೆ.", "ಭೂಮಿ"),
        ("ml-IN", "പന്തിന്റെ ചലനം", "പന്ത് എങ്ങോട്ട് പോകും?", "ഭൂമി അതിനെ താഴേക്ക് വലിക്കുന്നു.", "ഭൂമി"),
        ("pa-IN", "ਗੇਂਦ ਦੀ ਗਤੀ", "ਗੇਂਦ ਕਿੱਥੇ ਜਾਵੇਗੀ?", "ਧਰਤੀ ਇਸ ਨੂੰ ਹੇਠਾਂ ਖਿੱਚਦੀ ਹੈ।", "ਧਰਤੀ"),
        ("od-IN", "ବଲର ଗତି", "ବଲଟି କୁଆଡ଼େ ଯିବ?", "ପୃଥିବୀ ଏହାକୁ ତଳକୁ ଟାଣେ।", "ପୃଥିବୀ"),
    ],
)
def test_native_label_follows_its_spoken_word(tmp_path, orbit, code, title, phrase, ending, label):
    req = LessonRequest(topic="Why does a ball fall?", seconds=60, language=code)
    language = LANGUAGES[code]
    planner, brief = sarvam.request_body(req)["messages"]
    assert language.script in planner["content"]
    assert json.loads(brief["content"])["language"] == code
    orbit["scenes"][0]["title"] = title
    jobs = director_inputs(normalize_plan(orbit, req), req)
    assert all(j["language"] == code for j in jobs)
    teacher, outline = voiceover._request(jobs, None)["messages"]
    assert language.script in teacher["content"]
    assert title in outline["content"]
    job = {**jobs[0], "phrases": [phrase, ending]}

    def serve(request):
        system, message = json.loads(request.content)["messages"]
        assert language.script in system["content"] and "in English" in system["content"]
        assert json.loads(message["content"])["heading"] == title
        # The model places a translated label and the native label on the wrong beat.
        draft = {
            "composition": "A ball above Earth",
            "beats": {
                "ink_1": {
                    "drawing": "A red ball.",
                    "position": "center",
                    "labels": [{"text": s, "position": "below Earth"} for s in ("Earth", label)],
                },
                "ink_2": {"drawing": "The blue Earth.", "position": "below", "labels": []},
            },
        }
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": json.dumps(draft)}, "finish_reason": "stop"}]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        director, prompt = direction.direct(client=client, key="test", job=job, directory=tmp_path)
    assert director["script"] == f"{phrase} {ending}"
    board = json.loads(prompt)
    assert board["allowed_text"] == [title, label]
    assert language.script in board["lettering"]
    assert board["features"][0]["labels"] == []
    assert board["features"][1]["labels"][0]["text"] == label
    assert ending not in prompt and phrase not in prompt
    masks = [dict(text=label, kind="text", box=[10, 25, 20, 30], start_sample=300)]
    parts = [dict(id="earth", box=[5, 10, 25, 22])]
    assert _label_targets(masks, parts, director["beats"], 100) == {"earth": 1}


def test_vowel_signs_are_part_of_a_word():
    assert contains_name("यह है नीली धरती।", "नीली धरती")
    assert not contains_name("यह है नीली धरती।", "धरत")
    assert not contains_name("இது பூமியின் வடிவம்.", "பூமி")
    assert not contains_name("The Earth turns.", "Ear")


@pytest.mark.parametrize(
    "language,topic,sky,network",
    [
        ("gu-IN", "ચેતાકોષો કેવી રીતે સંચાર કરે છે?", "આકાશ વાદળી કેમ દેખાય છે?", "ન્યુરલ નેટવર્ક"),
        ("kn-IN", "ನರಕೋಶಗಳು ಹೇಗೆ ಸಂವಹನ ನಡೆಸುತ್ತವೆ?", "ಆಕಾಶ ಏಕೆ ನೀಲಿಯಾಗಿ ಕಾಣುತ್ತದೆ?", "ನ್ಯೂರಲ್ ನೆಟ್ವರ್ಕ್"),
        (
            "ml-IN",
            "ന്യൂറോണുകൾ എങ്ങനെ ആശയവിനിമയം നടത്തുന്നു?",
            "ആകാശം നീലനിറത്തിൽ കാണുന്നത് എന്തുകൊണ്ട്?",
            "ന്യൂറൽ നെറ്റ്വർക്ക്",
        ),
        ("pa-IN", "ਨਿਊਰੋਨ ਕਿਵੇਂ ਸੰਚਾਰ ਕਰਦੇ ਹਨ?", "ਅਸਮਾਨ ਨੀਲਾ ਕਿਉਂ ਹੈ?", "ਨਿਊਰਲ ਨੈੱਟਵਰਕ"),
        ("od-IN", "ନ୍ୟୁରନ୍ କିପରି ଯୋଗାଯୋଗ କରେ?", "ଆକାଶ ନୀଳ କାହିଁକି?", "ନ୍ୟୁରାଲ ନେଟୱର୍କ"),
    ],
)
def test_localized_science_keeps_subject_and_visual_constraints(language, topic, sky, network):
    assert "neurotransmitters" in visual_key(topic)
    assert "No red rays" in diagram_guidance(sky, language=language)
    assert not visual_key(network)
    assert "artificial units" in subject_rules(network)[0]


def test_rainbow_uses_one_reflection_and_returns_to_the_observer():
    topic = "बारिश के बाद इंद्रधनुष कैसे बनता है?"
    assert "lower LEFT" in diagram_guidance(topic)
    assert "reflects once" in diagram_guidance(topic, spoken=True)
    assert not diagram_guidance("What is a secondary rainbow?")
    assert not diagram_guidance("How do rainbow trout breathe?")


def test_scattering_does_not_convert_red_to_blue():
    brief = diagram_guidance("দিনের বেলা আকাশ নীল দেখায় কেন?", language="bn-IN")
    assert "A ray never changes color" in brief
    assert "No red rays" in brief
    assert "sun behind" in diagram_guidance("blue sky", spoken=True, language="bn-IN")


@pytest.mark.parametrize(
    "instruction",
    [
        "সূর্যের দিকে তাকিয়ে থাকলে চোখ লাল আলো পায়।",
        "सूरज की ओर देखो",
        "सूर्याकडे पाहा",
        "சூரியனைப் பார்",
        "సూర్యుడిని చూడండి",
        "સૂર્ય તરફ સીધું જુઓ",
        "ಸೂರ್ಯನನ್ನು ನೇರವಾಗಿ ನೋಡಿ",
        "സൂര്യനെ നേരിട്ട് നോക്കൂ",
        "ਸੂਰਜ ਵੱਲ ਸਿੱਧਾ ਦੇਖੋ",
        "ସୂର୍ଯ୍ୟ ଆଡ଼କୁ ସିଧା ଦେଖ",
        "Look at the sun",
    ],
)
def test_block_direct_sun_viewing_in_sky_demonstration(instruction):
    assert voiceover._direct_sun_view(instruction)
    assert not voiceover._direct_sun_view("নীল আলো সব দিক থেকে চোখে পৌঁছায়।")


def test_sun_viewing_draft_cannot_reach_bulbul_even_after_a_rewrite(tmp_path, orbit):
    req = LessonRequest(topic="আকাশ নীল কেন?", seconds=30, language="bn-IN")
    orbit["scenes"].pop()
    jobs = director_inputs(normalize_plan(orbit, req), req)
    calls = []

    def reply(request):
        calls.append(json.loads(request.content))
        draft = {sid: ["নীল আলো ছড়িয়ে পড়ে।", "সূর্যের দিকে তাকাই।"] for sid in ("s01", "s02")}
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": json.dumps(draft)}, "finish_reason": "stop"}]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        for _ in range(2):
            with pytest.raises(voiceover.RunError, match="No media"):
                voiceover.write_script(
                    client=client, key="test-only", jobs=jobs, directory=tmp_path
                )
    assert len(calls) == 2
    assert "No direct sun viewing" in calls[-1]["messages"][-1]["content"]
    assert not (tmp_path / "lesson-script.json").exists()


def test_native_rewrite_outranks_an_english_draft_at_the_exact_budget(tmp_path, orbit):
    req = LessonRequest(topic="How do plants make food?", seconds=30, language="te-IN")
    orbit["scenes"].pop()
    jobs = director_inputs(normalize_plan(orbit, req), req)
    wrong = {sid: ["A plant in a pot.", "word " * 19] for sid in ("s01", "s02")}
    native = {
        "s01": ["మొక్కకు ఆహారం ఎలా వస్తుంది?", "ఆకుకు సూర్యకాంతి అందుతుంది."],
        "s02": ["వేర్లు నీటిని గ్రహిస్తాయి.", "ఆకులో ఆహారం తయారవుతుంది."],
    }
    drafts = iter([wrong, native])

    def reply(request):
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": json.dumps(next(drafts))}, "finish_reason": "stop"}
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        for _ in range(2):
            assert (
                voiceover.write_script(
                    client=client, key="test-only", jobs=jobs, directory=tmp_path
                )
                == native
            )


def test_native_echo_counts_whole_words_and_respects_sentence_endings():
    opening = "गेंद धरती की ओर गिरती है क्योंकि धरती उसे खींचती है।"
    first = [opening, "इसे गुरुत्वाकर्षण कहते हैं।"]
    assert voiceover._without_echo([*first, opening]) == first
    short = "धरती उसे खींचती है।"
    assert voiceover._without_echo([*first, short]) == [*first, short]


def test_hindi_script_is_preserved_across_resume(tmp_path, orbit):
    req = LessonRequest(topic="गेंद नीचे क्यों गिरती है?", seconds=30, language="hi-IN")
    orbit["scenes"].pop()
    draft = {
        "s01": [
            "आप ऊपर की ओर गेंद उछालते हैं।",
            "वह थोड़ी दूर जाकर वापस क्यों आती है?",
            "धरती गेंद को पूरे समय अपनी ओर खींचती है।",
            "इसी खिंचाव का नाम गुरुत्वाकर्षण है।",
        ],
        "s02": [
            "ऊपर जाते समय भी गेंद पर यही बल लगता है।",
            "इसलिए उसकी रफ़्तार घटती जाती है।",
            "सबसे ऊँचे बिंदु पर वह पल भर रुकती है।",
            "फिर नीचे गिरते हुए उसकी रफ़्तार बढ़ती है।",
        ],
    }
    jobs = director_inputs(normalize_plan(orbit, req), req)
    requests = []

    def serve(request):
        requests.append(request)
        content = json.dumps(draft, ensure_ascii=False)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}
        )

    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        for _ in range(2):
            assert (
                voiceover.write_script(client=client, key="test", jobs=jobs, directory=tmp_path)
                == draft
            )
    assert len(requests) == 1
    assert json.loads((tmp_path / "lesson-script.json").read_bytes()) == draft


def test_default_language_keeps_older_receipts(orbit):
    req = LessonRequest(topic="Why does a ball fall?", seconds=60, language="en-IN")
    assert "language" not in json.loads(sarvam.request_body(req)["messages"][1]["content"])
    jobs = director_inputs(normalize_plan(orbit, req), req)
    assert all("language" not in job for job in jobs)


@pytest.mark.parametrize(
    "neurons,network,sky,pulley",
    [
        (
            "न्यूरॉन आपस में कैसे संवाद करते हैं?",
            "न्यूरल नेटवर्क कैसे सीखता है?",
            "आसमान नीला क्यों दिखता है?",
            "स्थिर चरखी कैसे काम करती है?",
        ),
        (
            "নিউরন কীভাবে যোগাযোগ করে?",
            "নিউরাল নেটওয়ার্ক কীভাবে শেখে?",
            "আকাশ কেন নীল দেখায়?",
            "স্থির কপিকল কীভাবে কাজ করে?",
        ),
        (
            "मज्जापेशी एकमेकांशी कसा संवाद साधतात?",
            "न्यूरल नेटवर्क कसे शिकते?",
            "आकाश निळं का दिसतं?",
            "स्थिर कप्पी कशी काम करते?",
        ),
        (
            "நியூரான்கள் எப்படி தொடர்பு கொள்கின்றன?",
            "நியூரல் நெட்வொர்க் எப்படி கற்கிறது?",
            "வானம் ஏன் நீலமாகத் தெரிகிறது?",
            "நிலையான கப்பி எப்படி வேலை செய்கிறது?",
        ),
        (
            "న్యూరాన్లు ఎలా సంభాషిస్తాయి?",
            "న్యూరల్ నెట్‌వర్క్ ఎలా నేర్చుకుంటుంది?",
            "ఆకాశం నీలంగా ఎందుకు కనిపిస్తుంది?",
            "స్థిర గిలక ఎలా పనిచేస్తుంది?",
        ),
    ],
)
def test_clear_science_questions_share_the_physical_reference(neurons, network, sky, pulley):
    assert visual_key(neurons) == visual_key("How neurons communicate")
    assert subject_rules(neurons) == subject_rules("How neurons communicate")
    assert subject_rules(network) == subject_rules("How neural networks learn")
    assert not visual_key(network)
    for spoken in (True, False):
        assert diagram_guidance(sky, spoken=spoken) == diagram_guidance("blue sky", spoken=spoken)
        assert diagram_guidance(pulley, spoken=spoken) == diagram_guidance(
            "fixed pulley", spoken=spoken
        )


def test_unrelated_or_conflicting_terms_do_not_force_illustrations():
    assert subject_rules("कृत्रिम न्यूरॉन कैसे काम करते हैं?") == subject_rules("Artificial neurons")
    assert subject_rules("दिमाग में न्यूरल नेटवर्क") == subject_rules("Brain neurons")
    assert not visual_key("न्यूरॉन में विद्युत संकेत कैसे चलता है?")
    assert not visual_key("मोटर न्यूरॉन संदेश कैसे भेजते हैं?")
    assert not diagram_guidance("स्थिर चरखी और चल चरखी में अंतर")
    assert not diagram_guidance("घर्षण वाली स्थिर चरखी")
    assert not diagram_guidance("नीला रंग कैसे बनाएं?")
    assert not subject_rules("मोबाइल नेटवर्क से संदेश भेजना")


@pytest.mark.parametrize(
    ("topic", "mechanism"),
    [
        ("પાણીમાં પેન્સિલ કેમ વાંકી દેખાય છે?", "submerged"),
        ("ಆಕಾಶವು ಏಕೆ ನೀಲಿಯಾಗಿ ಕಾಣುತ್ತದೆ?", "shorter blue"),
        ("മഴത്തുള്ളികൾ എങ്ങനെ ഉണ്ടാകുന്നു?", "collide"),
        ("ਰੌਸ਼ਨੀ ਅੱਗੇ ਹੱਥ ਰੱਖਣ ਤੇ ਪਰਛਾਵਾਂ ਕਿਉਂ ਬਣਦਾ ਹੈ?", "opaque"),
        ("ଚେରରୁ ପତ୍ରକୁ ପାଣି କିପରି ଯାଏ?", "xylem"),
    ],
)
def test_native_mechanisms_reach_both_boards_without_overriding_notes(topic, mechanism):
    from chalk.brief import teaching_guidance

    guide = teaching_guidance(topic)
    assert mechanism in guide["explanation"]
    assert len(guide["progression"]) == 2
    for board in guide["progression"]:
        assert board["teach"] and board["layout"]
    assert "progression" not in teaching_guidance(topic, from_notes=True)
