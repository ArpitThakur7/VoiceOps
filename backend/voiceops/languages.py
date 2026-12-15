"""Local Hindi/Hinglish intake and faithful renderings of reviewed English replies."""
import re
import unicodedata


def phrase_key(text):
    return " ".join(re.sub(r"[.!?,।॥…]", " ", unicodedata.normalize("NFC", text).casefold()).split())


# Whole utterances only. A translator must never grant consent.
CONFIRM = {
    "बुकिंग पक्की करें": "confirm booking",
    "बूकिंग पक्की करें": "confirm booking",
    "बूकिंग पक्कि करें": "confirm booking",
    "बुकिंग पक्की करे": "confirm booking",
    "बुकिंग कन्फर्म करो": "confirm booking",
    "बुकिंग कन्फ़र्म करो": "confirm booking",
    "बुकिंग कन्फर्म करें": "confirm booking",
    "बुकिंग कन्फ़र्म करें": "confirm booking",
    "booking pakki karein": "confirm booking",
    "booking confirm karo": "confirm booking",
    "बुकिंग confirm करो": "confirm booking",
    "बुकिंग confirm करें": "confirm booking",
    "रद्द करने की पुष्टि करें": "confirm cancellation", "radd karne ki pushti karein": "confirm cancellation",
    "समय बदलने की पुष्टि करें": "confirm reschedule", "samay badalne ki pushti karein": "confirm reschedule",
}


def confirmation_words(text):
    if "?" in text:
        return ""
    key = phrase_key(text)
    if key in CONFIRM:
        return CONFIRM[key]
    stripped = re.sub(
        r"^(?:yes|yeah|ok|okay|haan|han|haanji|hanji|ji\s+haan|ji|हाँ|हां|जी\s+हाँ|जी|ठीक\s+है|कृपया|please)\s+",
        "",
        key,
    )
    if stripped in CONFIRM:
        return CONFIRM[stripped]
    return stripped if stripped in {"confirm booking", "confirm cancellation", "confirm reschedule"} else key


COMMANDS = {
    "मैंने कोशिश की": "I tried it", "maine try kiya": "I tried it",
    "अभी नहीं": "not yet", "abhi nahi": "not yet",
    "अभी बुक मत करो": "do not book", "abhi book mat karo": "do not book",
    "कोड अभी भी दिख रहा है": "the code is still there",
    "पहला स्लॉट चुनें": "prepare the first slot", "pehla slot chuno": "prepare the first slot",
    "पहला स्लॉट चुनो": "prepare the first slot",
    "ऑपरेटर से बात करनी है": "I want to speak to an operator",
    "operator से बात करनी है": "I want to speak to an operator",
    "operator se baat karni hai": "I want to speak to an operator",
    "मेरी बुकिंग दिखाओ": "list my bookings", "meri booking dikhao": "list my bookings",
    "यह फोटो इस्तेमाल करें": "use that photo", "यह फ़ोटो इस्तेमाल करें": "use that photo",
    "ye photo use karo": "use that photo", "yeh photo use karo": "use that photo",
    "ye photo istemal karo": "use that photo",
}


def clean_hindi_transcript(text):
    """Collapse repeated Devanagari combining mark loops emitted on trailing noise."""
    return re.sub(r"([\u0900-\u0903\u093a-\u094f\u0951-\u0957])\1+", r"\1", text)


def normalize_identifiers(text):
    """Normalize common Whisper renderings of demo identifiers and phonetic appliance terms."""
    text = clean_hindi_transcript(text)
    text = text.translate(str.maketrans("०१२३४५६७८९", "0123456789"))
    text = re.sub(r"एस्टर|ऐस्टर|अस्टर|आस्तर|आस्टर|एस्तार", "Aster", text)
    for spoken, digits in (("एक सौ", "100"), ("सौ", "100"), ("दो सौ", "200"), ("चौबीस", "24"), ("ग्यारह", "11")):
        text = re.sub(r"(डी|दी|ई|एद|एे|ऐ)[\s-]+" + spoken, lambda m: ("D" if m[1] in {"डी", "दी"} else "E") + digits, text)
    for spoken, code in ((r"(?:डी|दी|d|dee)[ -]+(?:one hundred|वन हंड्रेड|ek sau)", "D100"),
                         (r"(?:डी|दी|d|dee)[ -]+(?:two hundred|टू हंड्रेड|do sau)", "D200"),
                         (r"(?:ई|एद|एे|ऐ|e|ee)[ -]+(?:twenty[ -]?four|ट्वेंटी फोर|chaubis|chaubees)", "E24"),
                         (r"(?:ई|एद|एे|ऐ|e|ee)[ -]+(?:eleven|इलेवन|gyarah|gyaarah)", "E11")):
        text = re.sub(r"(?<!\w)" + spoken + r"(?!\w)", code, text, flags=re.I)
    text = re.sub(r"(?<![A-Za-z0-9\u0900-\u097F])(डी|दी|ई|एद|एे|ऐ)[ -]*(\d+)",
                  lambda m: ("D" if m[1] in {"डी", "दी"} else "E") + m[2], text)
    phonetic_terms = (
        (r"(?:डिश|दिश|दिष्|औइश)\s*(?:[्]?व[ॉा][शस][रव]|वाश[्]?[रवय\u093e]+)|दिश्वाश[्]?[रवय\u093e]*|दिश्वाशा[वर]?", "dishwasher"),
        (r"(?:व[ॉा]शिंग|वाशिंग|वाशि[ँंग])\s*मश[ीि]न", "washing machine"),
        (r"माइक्रोवेव|माएक्रोवेव|मैक्रोवेव", "microwave"),
        (r"रेफ[़्]?रिजरेटर|फ[़्]?र[ीि]ज|(?<![\u0900-\u097FA-Za-z0-9])प्रिज(?![\u0900-\u097FA-Za-z0-9])", "refrigerator"),
        (r"(?<![\u0900-\u097FA-Za-z0-9])(?:ड्रायर|द्रायर)(?![\u0900-\u097FA-Za-z0-9])", "dryer"),
        (r"(?<![\u0900-\u097FA-Za-z0-9])(?:ओवन|अवन)(?![\u0900-\u097FA-Za-z0-9])", "oven"),
        (r"[डद]ि[सश][्]?पले[ईय]?", "display"),
        (r"(?<![\u0900-\u097FA-Za-z0-9])(?:ब्लैंक|बलंक)(?![\u0900-\u097FA-Za-z0-9])", "blank"),
        (r"स्क्रीन|इंश्क्रीन|स्क्रिन|इसक्रिन", "screen"),
        (r"(?<![\u0900-\u097FA-Za-z0-9])लाइ[दट](?![\u0900-\u097FA-Za-z0-9])", "light"),
        (r"(?:एरर|एरे|ऐरे|एड़|ऐरर)\s*(?:कोड|कोद|को)", "error code"),
        (r"(?:सर्विस|सरविस|सर्फ़िस|सर्विस्)\s*(?:फीस|फी|भी|पी|फ़ीस)|सरविस्[पवट][ीि]|साविस्पी", "service fee"),
        (r"(?<![\u0900-\u097FA-Za-z0-9])(?:स्लॉट|स्लात|सलात|सलोट)(?![\u0900-\u097FA-Za-z0-9])", "slot"),
        (r"(?<![\u0900-\u097FA-Za-z0-9])(?:अवेलेबल|अवेलिबल|अवेलबल)(?![\u0900-\u097FA-Za-z0-9])", "available"),
        (r"(?:ऑपरेटर|आपरेटर|आप[:ः]?रेरेर|आपर\s*ए[़र]+)", "operator"),
        (r"अप[ॉा][इय]?ंट्?म[ेंे]?ट|अपाविंट्मन|अपाव्ट्मन", "appointment"),
        (r"संट्रल|सेंट्रल", "Central"),
    )
    for pattern, replacement in phonetic_terms:
        text = re.sub(pattern, replacement, text)
    return text


def identifiers(text):
    matches = re.findall(r"(?<![A-Za-z0-9])(?:[A-Za-z]{1,4}|[A-Za-z][ -])\d+(?![A-Za-z0-9])", text)
    return {re.sub(r"[\s-]", "", s.upper()) for s in matches}


# Keep the cited source verbatim in the evidence card. Only these known steps
# have hand-authored Hindi renderings; imported steps retain their source text.
REPLIES = {
    "What is the exact model on the appliance label? I need one model to look up its manual.":
        "उपकरण के लेबल पर कौन सा मॉडल लिखा है? उसी मॉडल का मैनुअल देखना है।",
    "I couldn't understand that turn. Please repeat the appliance model or your request.":
        "कृपया मॉडल नंबर या अपना सवाल एक बार फिर बताइए।",
    "Tell me your appliance model and symptom, or ask for a service visit.":
        "अपना मॉडल नंबर और समस्या बताइए। आप सर्विस विज़िट के लिए भी पूछ सकते हैं।",
    "E24 means delay start is enabled. Read the delay time beside the clock icon.":
        "E24 का मतलब है कि मशीन देर से शुरू होने के लिए सेट है। घड़ी के निशान के पास लिखा समय पढ़िए।",
    "Press Delay until the display shows zero hours.": "Delay बटन तब तक दबाइए जब तक डिस्प्ले पर शून्य घंटे न दिखें।",
    "Look for the padlock symbol beside the buttons.": "बटनों के पास ताले का निशान देखिए।",
    "Hold the Lock button for three seconds, then release it.": "Lock बटन तीन सेकंड दबाकर छोड़िए।",
    "Press Sound and choose Quiet.": "Sound दबाइए और Quiet चुनिए।",
    "Press Acknowledge to clear the green indicator.": "हरी बत्ती हटाने के लिए Acknowledge दबाइए।",
    "Press Display and select a brighter level.": "Display दबाकर चमक का ऊँचा स्तर चुनिए।",
    "Tap Display once and check whether the panel lights up.": "Display एक बार छूकर देखिए कि पैनल जलता है या नहीं।",
    "Read the time next to the clock and check whether an error code is visible.":
        "घड़ी के पास लिखा समय पढ़िए और देखिए कि कोई एरर कोड दिख रहा है या नहीं।",
    "E24 means the rinse aid reminder is enabled. Look for the sparkling drop icon on the display.":
        "E24 का मतलब है कि रिंस एड का रिमाइंडर चालू है। डिस्प्ले पर चमकती बूँद का निशान देखिए।",
    "Select Reminder in the display menu to read the rinse aid message.": "रिंस एड का संदेश पढ़ने के लिए डिस्प्ले मेन्यू में Reminder चुनिए।",
    "Look for the word Demo on the home screen.": "होम स्क्रीन पर Demo शब्द देखिए।",
    "Open Settings and turn Demo mode off.": "Settings खोलकर Demo मोड बंद कीजिए।",
    "Open Settings, select Sound, and choose Quiet.": "Settings खोलिए, Sound चुनिए और फिर Quiet चुनिए।",
    "Select Done on the display to clear the green indicator.": "हरी बत्ती हटाने के लिए डिस्प्ले पर Done चुनिए।",
    "Open Settings, select Brightness, and raise it one level.": "Settings में Brightness चुनकर चमक एक स्तर बढ़ाइए।",
    "Did that help?": "क्या इससे मदद मिली?",
    "Did that step resolve the issue?": "क्या इससे समस्या हल हो गई?",
    "I'm glad that worked. I've marked the issue resolved.": "अच्छा, समस्या हल हो गई। मैंने इसे दर्ज कर लिया है।",
    "Did you try the step from the manual, or would you like me to repeat it?": "क्या आपने मैनुअल वाला कदम आज़माया या मैं उसे दोहराऊँ?",
    "Is the display blank, or does it show a clock icon?": "स्क्रीन खाली है या उस पर घड़ी का निशान दिखता है?",
    "Do you hear it when pressing a button, or during the wash cycle?": "आवाज़ बटन दबाने पर आती है या धुलाई के दौरान?",
    "I've stopped troubleshooting.": "ठीक है, मैंने जाँच रोक दी है।",
    "How is the appliance behaving now?": "अब उपकरण कैसा चल रहा है?",
    "You reported trying:": "आपने बताया था कि आपने यह कदम आज़माया था।",
    "Last suggested:": "पिछली बार यह सुझाव दिया था।",
    "I'll wait. You can choose a slot again when you're ready.": "ठीक है। तैयार होने पर आप फिर से समय चुन सकते हैं।",
    "There is no current proposal to confirm. Check availability and choose a slot first.":
        "पुष्टि के लिए कोई प्रस्ताव खुला नहीं है। पहले उपलब्ध समय देखकर एक स्लॉट चुनिए।",
    "The proposal has been discarded. Your saved bookings are unchanged.": "प्रस्ताव हटा दिया है। आपकी मौजूदा बुकिंग में कोई बदलाव नहीं हुआ।",
    "There are no available demo slots in the next seven days.": "अगले सात दिनों में कोई डेमो स्लॉट खाली नहीं है।",
    "You have no saved demo bookings.": "आपकी कोई डेमो बुकिंग दर्ज नहीं है।",
    "The saved booking reference is on screen. No payment was taken.": "बुकिंग नंबर स्क्रीन पर है। कोई भुगतान नहीं लिया गया।",
    "Choose a slot on screen or say prepare the first slot.": "स्क्रीन पर समय चुनिए या कहिए, पहला स्लॉट चुनें।",
    "Say confirm booking or press Confirm demo booking to save it.": "सहेजने के लिए कहिए, बुकिंग पक्की करें, या स्क्रीन पर पुष्टि का बटन दबाइए।",
    "It remains active until you say confirm cancellation or press the matching button.":
        "बुकिंग अभी सक्रिय है। रद्द करने के लिए कहिए, रद्द करने की पुष्टि करें, या स्क्रीन पर पुष्टि कीजिए।",
    "Your original visit is kept unless this succeeds. Say confirm reschedule to proceed.":
        "बदलाव सफल होने तक पुराना समय कायम है। आगे बढ़ने के लिए कहिए, समय बदलने की पुष्टि करें।",
    "Demo diagnostic visit only. The visit fee excludes parts and repairs.":
        "यह केवल डेमो जाँच है। पुर्ज़े और मरम्मत इस शुल्क में शामिल नहीं हैं।",
    "No payment is collected. A real technician will not be dispatched.":
        "कोई भुगतान नहीं लिया जाता। असली तकनीशियन नहीं भेजा जाएगा।",
    "You may cancel or reschedule a future demo visit after reviewing and confirming the change.":
        "आने वाली डेमो विज़िट का बदलाव देखकर और पुष्टि करके आप उसे रद्द कर सकते हैं या उसका समय बदल सकते हैं।",
    "Your saved visits are on screen.": "आपकी दर्ज विज़िट स्क्रीन पर हैं।",
    "The booking reference stays the same.": "बुकिंग नंबर वही है।",
    "Its record remains in saved bookings, and no payment was taken.": "इसका रिकॉर्ड सहेजा गया है। कोई भुगतान नहीं लिया गया।",
    "What appliance and symptom should we record for the new case?": "नए केस में किस उपकरण और समस्या का विवरण दर्ज करें?",
    "I couldn't find an open case for that appliance. What model and symptom do you have?":
        "इस उपकरण का कोई खुला केस नहीं मिला। मॉडल और समस्या बताइए।",
    "Choose one of the listed case numbers.": "सूची में से एक केस नंबर चुनिए।",
    "Which open case?": "कौन सा खुला केस चाहिए?",
    "Say the case number.": "केस नंबर बताइए।",
    "Please select a photo first, or tell me what the display says.": "पहले फ़ोटो चुनिए या बताइए कि डिस्प्ले पर क्या लिखा है।",
    "Did you try the step, or would you like to skip it?": "क्या आपने यह कदम आज़माया या इसे छोड़ना चाहेंगे?",
    "The manual has been revised. What is the current error code or symptom?": "मैनुअल बदल गया है। अभी कौन सी समस्या या कोड दिख रहा है?",
    "Did the step help? You can also ask me to repeat it or skip it.": "क्या इससे मदद मिली? आप इसे दोहराने या छोड़ने को भी कह सकते हैं।",
    "I don't have a current reviewed step for that answer. Would you like an operator or a service visit?":
        "इसके लिए मैनुअल में जाँचा हुआ कदम नहीं मिला। ऑपरेटर से बात करेंगे या सर्विस विज़िट चाहिए?",
    "I don't have a reviewed step for that issue. You can ask for an operator or describe a new symptom.":
        "इस समस्या के लिए मैनुअल में जाँचा हुआ कदम नहीं मिला। आप ऑपरेटर से बात कर सकते हैं या दूसरी समस्या बता सकते हैं।",
    "I couldn't select a supported manual step for that description. Can you give the exact error code, or ask for an operator?":
        "इस विवरण के लिए मैनुअल का सटीक कदम नहीं मिला। क्या आप सही एरर कोड बता सकते हैं या ऑपरेटर से बात करेंगे?",
    "I couldn't open the manual library. Please try again or ask for an operator.":
        "मैनुअल लाइब्रेरी खुल नहीं पाई। कृपया फिर से कोशिश करें या ऑपरेटर से बात करें।",
    "Please name your appliance or ask for available visits.":
        "कृपया अपने उपकरण का नाम बताइए या उपलब्ध समय पूछिए।",
    "That booking step was not completed. Please use its on-screen button or try again.":
        "बुकिंग का यह चरण पूरा नहीं हो सका। कृपया स्क्रीन वाले बटन का इस्तेमाल करें या फिर से कहें।",
    "Speak in English": "Speak in English",
    "Demo diagnostic visit only. The visit fee excludes parts and repairs.":
        "यह सिर्फ demo checkup है, इसमें parts और repair शामिल नहीं हैं।",
    "No payment is collected. A real technician will not be dispatched.":
        "कोई payment नहीं ली जाती, और यह demo mode है तो real technician नहीं आएगा।",
    "You may cancel or reschedule a future demo visit after reviewing and confirming the change.":
        "आप अपनी upcoming demo visit को review करके cancel या reschedule भी कर सकते हैं।",
    "The local model took too long. Please try that request again.":
        "स्थानीय मॉडल से जवाब मिलने में समय लग गया। कृपया अपनी बात फिर से कहिए।",
    "The local model took too long or is restarting. Please try that request again.":
        "स्थानीय मॉडल से जवाब मिलने में समय लग गया या वह फिर से शुरू हो रहा है। कृपया अपनी बात फिर से कहिए।",
    "Ask to list saved bookings before selecting one.":
        "किसी बुकिंग को चुनने से पहले अपनी सहेजी गई बुकिंग देखने के लिए कहिए।",
    "Your earlier demo booking is already saved. Its reference is on screen.":
        "आपकी पिछली डेमो बुकिंग पहले से सहेजी हुई है। उसका नंबर स्क्रीन पर है।",
    "Please clarify which appliance needs the visit.":
        "कृपया स्पष्ट करें कि किस उपकरण के लिए विज़िट चाहिए।",
}


HINGLISH_WORDS = frozenset({
    "mera", "meri", "mere", "miri", "mujhe", "mujhko", "humara", "hamara",
    "aap", "aapka", "aapki", "aapke", "apna", "apni", "apne", "tum", "tumhara",
    "kya", "kaise", "kaisa", "kaisi", "kitna", "kitni", "kitne", "kaun",
    "kab", "kahan", "kaha", "kyun", "kyu", "kyunki", "kyon", "isliye",
    "nahi", "nahin", "nhi", "haan", "haanji", "hanji", "hain", "hoon", "hai", "tha", "thi",
    "theek", "thik", "accha", "achha", "acha", "sahi", "galat", "bilkul",
    "abhi", "pehle", "baad", "jaldi", "phir", "fir", "lekin", "magar", "shayad", "zaroor",
    "aaj", "kal", "parso", "subah", "subha", "shaam", "raat", "waqt", "samay",
    "karo", "kardo", "karlo", "karna", "karni", "karke", "karein", "karenge", "kijiye", "kar",
    "dijiye", "deejie", "lijiye", "milega", "milegi", "milenge", "chalega", "chalegi",
    "raha", "rahi", "rahe", "hoga", "hogi", "gaya", "gayi", "jayega", "jayegi", "jaega", "aayega", "aayegi",
    "chalu", "kaam", "paani", "pani", "batao", "bataiye", "batana", "bata", "dekho", "dekhiye",
    "dikh", "dikha", "dikhai", "samajh", "samjhe", "samjho", "samajhte", "smjh", "mein", "chahiye",
    "chahta", "chahti", "sakta", "sakti", "sakte", "pucho", "puchna", "bolo", "boliye", "suno", "suniye",
    "bhej", "bhejo", "bhejna", "pakki", "sunai", "awaz", "aawaz", "awaj", "darwaza", "bijli",
    "dikkat", "pareshani", "samasya", "kharab", "kharaab", "gadbad", "thanda", "thandi", "garam",
    "khul", "chal", "nikal", "nikalta", "tapak", "ruko", "rukiye", "madad",
    "namaste", "namaskar", "dhanyavaad", "dhanyawad", "shukriya", "kripya", "kripaya", "krpya",
    "koi", "kuch", "sab", "saara", "saari", "sirf", "dono", "alag", "saath", "bina",
    "yahan", "wahan", "idhar", "udhar", "baare", "baat", "liye", "kiliye",
    "baje", "ghante", "rupaye", "rupaiye",
    "wala", "wali", "wale", "toh", "bhai", "bhaiya", "didi", "sahab", "yaar",
    "bohot", "bahut", "zyada", "thoda", "thodi",
    "ek", "teen", "chaar", "paanch", "chhe", "saat", "aath", "nau", "das", "sau", "hazaar", "hazar",
})

_HINGLISH_PHRASES_RE = re.compile(
    r"\b(?:band ho|band hai|band kar|kar do|kar lo|kar de|ho raha|ho rahi|ho gaya|ho gayi|"
    r"aa raha|aa rahi|ja raha|ja rahi|chal raha|chal rahi|lag raha|lag rahi|"
    r"nahi ho|nahi aa|nahi chal|bata do|de do|le lo|ke liye|ke baare|"
    r"kal subah|kal subha|aaj subah)\b"
    r"|\b(?:ka|ki|ke|ko|se|ne|mein|me)\s+(?:price|fee|cost|slot|booking|visit|problem|issue|"
    r"error|display|screen|door|light|button|time|aawaz|awaz|paani|pani|andar|bahar|liye|baare|baat)\b"
    r"|\b(?:price|fee|cost|slot|booking|visit|problem|issue|error|display|screen|oven|fridge|"
    r"refrigerator|dishwasher|dryer|microwave|washing machine)\s+(?:ka|ki|ke|ko|se|mein|me)\b"
)


def detect_turn_language(text):
    """Return 'hinglish' for Hindi/Hinglish utterances and 'en' for pure English."""
    if not text or not text.strip():
        return "en"
    if re.search(r"[\u0900-\u097F]", text):
        return "hinglish"
    lowered = text.casefold()
    words = set(re.findall(r"[a-z]+", lowered))
    if words & HINGLISH_WORDS or _HINGLISH_PHRASES_RE.search(lowered):
        return "hinglish"
    return "en"


HINDI_PATTERNS = (
    (r"^Your ([^.]+)\.$", r"आपका \1।"),
    (r"For your (.+?), tell me the model and the error code or symptom, or ask for a service visit\.",
     r"आपके \1 का मॉडल और समस्या बताइए, या सर्विस विज़िट के लिए पूछिए।"),
    (r"For ([^,\n]+), page (\d+)\.", r"\1 के मैनुअल का पन्ना \2।"),
    (r"What error code or symptom do you see on your (.+?)\?", r"आपके \1 पर क्या कोड या समस्या दिख रही है?"),
    (r"Continuing the (.+?) case\.", r"\1 का केस फिर से खोल लिया है।"),
    (r"I found an? (.+?) visit\. (.+?), for (\d+) rupees\.", r"\1 की विज़िट का समय \2 है। शुल्क \3 रुपये है।"),
    (r"Review the demo (.+?) visit on (.+?), in (.+?), for (\d+) rupees\.", r"डेमो \1 विज़िट का प्रस्ताव देखिए। समय \2, क्षेत्र \3 और शुल्क \4 रुपये है।"),
    (r"Review cancellation of your demo (.+?) visit on (.+?)\.", r"\1 की \2 वाली डेमो विज़िट रद्द करने का प्रस्ताव देखिए।"),
    (r"Review moving your demo (.+?) visit to (.+?), for (\d+) rupees\.", r"\1 की डेमो विज़िट का नया समय \2 और शुल्क \3 रुपये है।"),
    (r"Your demo (.+?) visit is confirmed for (.+?)\.", r"आपकी \1 की डेमो विज़िट \2 के लिए पक्की हो गई है।"),
    (r"Your visit is confirmed for (.+?)\.", r"आपकी विज़िट \1 के लिए पक्की है।"),
    (r"The demo (.+?) diagnostic visit costs (\d+) rupees and lasts (\d+) minutes\.",
     r"\1 की डेमो जाँच का शुल्क \2 रुपये है और इसकी अवधि \3 मिनट है।"),
    (r"Your demo (.+?) visit has been cancelled\.", r"आपकी \1 की डेमो विज़िट रद्द हो गई है।"),
    (r"Your demo (.+?) visit has been rescheduled to (.+?)\.", r"आपकी \1 की डेमो विज़िट का नया समय \2 है।"),
    (r"I couldn't verify a reviewed step for that issue in the (.+?) manual\. You can ask for an operator\.",
     r"\1 के मैनुअल में इस समस्या का जाँचा हुआ कदम नहीं मिला। आप ऑपरेटर से बात कर सकते हैं।"),
    (r"Which description fits\? (.+?)\. Say first, second, or the section name\.",
     r"कौन सा विवरण सही लगता है? \1। पहला, दूसरा या सेक्शन का नाम बताइए।"),
)

HINGLISH_REPLIES = {
    "What is the exact model on the appliance label? I need one model to look up its manual.":
        "आपके appliance के लेबल पर exact model क्या लिखा है? बताइए तो मैं उसका manual चेक करूँ।",
    "I couldn't understand that turn. Please repeat the appliance model or your request.":
        "माफ़ कीजिए, आपकी बात साफ़ सुनाई नहीं दी। आप appliance का model या सवाल फिर से बोलेंगे?",
    "Tell me your appliance model and symptom, or ask for a service visit.":
        "आप अपने appliance का model और issue बताइए, या चाहें तो service visit के लिए भी बोल सकते हैं।",
    "Did that help?": "क्या इससे problem ठीक हुई?",
    "Did that step resolve the issue?": "क्या इस step से issue solve हुआ?",
    "I'm glad that worked. I've marked the issue resolved.": "बढ़िया, issue solve हो गया! मैंने इसे resolved mark कर दिया है।",
    "Did you try the step from the manual, or would you like me to repeat it?":
        "क्या आपने manual वाला step try किया, या मैं उसे एक बार फिर बताऊँ?",
    "I've stopped troubleshooting.": "ठीक है, मैंने troubleshooting यहीं रोक दी है।",
    "How is the appliance behaving now?": "अब आपका appliance कैसा चल रहा है?",
    "I don't have a reviewed step for that issue. You can ask for an operator or describe a new symptom.":
        "इस issue के लिए manual में reviewed step नहीं मिला। आप operator से बात कर सकते हैं या नया issue बता सकते हैं।",
    "I couldn't select a supported manual step for that description. Can you give the exact error code, or ask for an operator?":
        "इस description के लिए manual का exact step नहीं मिला। क्या आप exact error code बता सकते हैं या operator से बात करेंगे?",
    "I couldn't open the manual library. Please try again or ask for an operator.":
        "Manual library अभी खुल नहीं पाई। कृपया फिर से try करें या operator से बात करें।",
    "There are no available demo slots in the next seven days.":
        "अगले 7 दिनों में कोई demo slot available नहीं है।",
    "You have no saved demo bookings.": "अभी आपकी कोई saved demo booking नहीं है।",
    "The saved booking reference is on screen. No payment was taken.":
        "आपका booking reference स्क्रीन पर है। कोई payment नहीं लिया गया है।",
    "Choose a slot on screen or say prepare the first slot.":
        "स्क्रीन पर कोई slot चुन लीजिए, या बोलिए 'पहला स्लॉट चुनें'।",
    "Say confirm booking or press Confirm demo booking to save it.":
        "बुक करने के लिए 'confirm booking' बोलिए या स्क्रीन पर Confirm बटन दबाइए।",
    "The booking reference stays the same.": "आपका booking reference same रहेगा।",
    "Your saved visits are on screen.": "आपकी saved visits स्क्रीन पर दिख रही हैं।",
    "Please name your appliance or ask for available visits.":
        "बताइए किस appliance में issue है, या available visit slots पूछ लीजिए।",
    "Please clarify which appliance needs the visit.":
        "बताइए किस appliance के लिए service visit चाहिए।",
    "Demo diagnostic visit only. The visit fee excludes parts and repairs.":
        "यह सिर्फ demo checkup है, इसमें parts और repair शामिल नहीं हैं।",
    "No payment is collected. A real technician will not be dispatched.":
        "कोई payment नहीं ली जाती, और यह demo mode है तो real technician नहीं आएगा।",
    "You may cancel or reschedule a future demo visit after reviewing and confirming the change.":
        "आप अपनी upcoming demo visit को review करके cancel या reschedule भी कर सकते हैं।",
    "The local model took too long. Please try that request again.":
        "जवाब आने में थोड़ा समय लग गया। एक बार फिर से बोलेंगे?",
    "The local model took too long or is restarting. Please try that request again.":
        "सिस्टम अभी तैयार हो रहा है। कृपया अपनी बात एक बार फिर बोलिए।",
}

HINGLISH_PATTERNS = (
    (r"^Your ([^.]+)\.$", r"आपका \1।"),
    (r"For your (.+?), tell me the model and the error code or symptom, or ask for a service visit\.",
     r"आपके \1 के लिए model और error code या issue बताइए, या service visit के लिए बोल सकते हैं।"),
    (r"For ([^,\n]+), page (\d+)\.", r"\1 के मैनुअल का पन्ना \2।"),
    (r"What error code or symptom do you see on your (.+?)\?", r"आपके \1 पर कौन सा error code या issue आ रहा है?"),
    (r"Continuing the (.+?) case\.", r"\1 का case फिर से खोल लिया है।"),
    (r"I found an? (.+?) visit\. (.+?), for (\d+) rupees\.", r"\1 का visit slot \2 को available है, और fee \3 रुपये है।"),
    (r"Review the demo (.+?) visit on (.+?), in (.+?), for (\d+) rupees\.",
     r"\1 की demo visit का proposal देख लीजिए: \2 को, \3 में, fee \4 रुपये है।"),
    (r"Review cancellation of your demo (.+?) visit on (.+?)\.",
     r"\1 की \2 वाली demo visit cancel करने का proposal देख लीजिए।"),
    (r"Review moving your demo (.+?) visit to (.+?), for (\d+) rupees\.",
     r"\1 की demo visit को \2 पर shift करने का proposal देख लीजिए, fee \3 रुपये है।"),
    (r"Your demo (.+?) visit is confirmed for (.+?)\.", r"आपकी \1 की demo visit \2 के लिए confirm हो गई है।"),
    (r"Your visit is confirmed for (.+?)\.", r"आपकी visit \1 के लिए confirm हो गई है।"),
    (r"The demo (.+?) diagnostic visit costs (\d+) rupees and lasts (\d+) minutes\.",
     r"\1 की demo checkup visit की fee \2 रुपये है और यह \3 minutes की होती है।"),
    (r"Your demo (.+?) visit has been cancelled\.", r"आपकी \1 की demo visit cancel हो गई है।"),
    (r"Your demo (.+?) visit has been rescheduled to (.+?)\.", r"आपकी \1 की demo visit अब \2 के लिए reschedule हो गई है।"),
    (r"I couldn't verify a reviewed step for that issue in the (.+?) manual\. You can ask for an operator\.",
     r"\1 के manual में इस issue का exact step नहीं मिला। आप चाहें तो operator से बात कर सकते हैं।"),
    (r"Which description fits\? (.+?)\. Say first, second, or the section name\.",
     r"इनमें से कौन सा description सही है? \1। First, second या section का नाम बोलिए।"),
)


def _apply_reply_rules(text, table, patterns, step_translations=None):
    if step_translations:
        for original, translated in step_translations.items():
            text = text.replace(original, translated)
    for original, translated in table.items():
        text = text.replace(original, translated)
    for pattern, replacement in patterns:
        text = re.sub(pattern, replacement, text)
    return text


def hindi_reply(text, step_translations=None):
    return _apply_reply_rules(text, REPLIES, HINDI_PATTERNS, step_translations)


def hinglish_reply(text, step_translations=None):
    # Overlay conversational Hinglish phrasing over the full Hindi table so
    # less common prompts still stay natural Hindi rather than raw English.
    merged = {**REPLIES, **HINGLISH_REPLIES}
    return _apply_reply_rules(text, merged, HINGLISH_PATTERNS, step_translations)
