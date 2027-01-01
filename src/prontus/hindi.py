"""Everyday commands in Hindi and Hinglish, turned into the plain English that Reflex and skills already understand.

"notes kholo aur namaste likho" and "नोट्स खोलो और नमस्ते लिखो" both become: open notes, then type “namaste / नमस्ते”.
Words the owner wants typed or searched stay exactly as they were said. Anything else goes to the planner, as it was said.
"""

from __future__ import annotations

import re
from itertools import combinations

from prontus.reflex import SEARCH, SITES

# Devanagari as the speech model writes it, including English words, to the Latin spelling used below.
WORDS = {k: v for line in """
खोलो kholo|खोल khol|खोलिए kholo|ओपन open|करो karo|कर kar|करें karo|कीजिए karo|करना karo|दो do|दीजिए do|देना do|दे do|पर pe|पे pe|में mein
को ko|का ka|की ki|के ke|से se|और aur|फिर phir|उसके uske|बाद baad|नीचे neeche|ऊपर upar|थोड़ा thoda|थोडा thoda|सबसे sabse|स्क्रॉल scroll|जाओ jao
जाएं jao|क्लिक click|दबाओ dabao|दबा daba|टैप tap|टाइप type|लिखो likho|लिख likh|लिखिए likho|बंद band|सेव save|कॉपी copy|पेस्ट paste|अनडू undo
सब sab|सेलेक्ट select|सिलेक्ट select|नया naya|नई nayi|टैब tab|विंडो window|रिफ्रेश refresh|रीलोड reload|वापस wapas|पीछे peeche|आगे aage
सर्च search|ढूंढो dhundo|ढूँढो dhundo|खोजो khojo|चलाओ chalao|चला chala|बजाओ bajao|प्ले play|भेजो bhejo|भेज bhej|मैसेज message|कि ki|याद yaad
दिलाना dilana|दिलाओ dilana|मुझे mujhe|कहाँ kahan|कहां kahan|है hai|एंटर enter|ज़रा zara|जरा zara|प्लीज please|प्लीज़ please|भाई bhai|यार yaar
हिंदी hindi|अंग्रेजी english|सेटिंग्स settings|बटन button|ज़ूम zoom|जूम zoom|इन in|आउट out|गूगल google|यूट्यूब youtube|जीमेल gmail|सेंड send
कैंसल cancel|ओके ok|नेक्स्ट next|डिलीट delete
पॉज pause|वीडियो video|विडियो video|यूडियो video|ऑडियो audio|फर्स्ट first|पहला pehla|पहली pehli|मत mat|नहीं nahi|ना na|आवाज awaaz|आवाज़ awaaz|वॉल्यूम volume|वॉल्यूम volume|साउंड sound|म्यूट mute|कम kam|ज्यादा zyada|ज़्यादा zyada|बढ़ाओ badhao|बढ़ा badha
घटाओ ghatao|तेज tez|तेज़ tez|धीमा dheema|धीमी dheemi|गाना gaana|गाने gaane|म्यूजिक music|म्यूज़िक music|रोको roko|रुको ruko|अगला agla|अगली agli
पिछला pichla|पिछली pichli|स्क्रीनशॉट screenshot|स्क्रीन screen|लो lo|ले le|लॉक lock|डार्क dark|लाइट light|मोड mode|ब्राइटनेस brightness|रोशनी roshni
दिखाओ dikhao|दिखा dikha|बताओ batao|पेज page|वाला wala|वाली wali|इसे ise|इसको isko|ये ye|यह yeh|ब्राउज़र browser|ब्राउज़र browser|ब्राउजर browser
ऐप app|एप app|कैलकुलेटर calculator|कैमरा camera|नोट note|बना bana|बनाओ banao|दिखाइए dikhao|चाहिए chahiye|कराओ karo|जल्दी jaldi|मेरा mera|मेरी meri
""".strip().splitlines() for k, v in (pair.split() for pair in line.split("|"))}

DO = r"(?:kar ?(?:do|de|dena|dijiye|dijiyega|lo)|kariye|kijiye|karo|karna|karde|kar)"
OPEN = rf"(?:khol(?:o|iye|na|iyega)?|khol ?(?:do|de|dena|dijiye|lo)|open {DO}|open|launch {DO}|start {DO}|chalu {DO}|on {DO}|dikha(?:o|iye|na)|dikha ?(?:do|de)|pe (?:jao|chalo|le chalo)|par (?:jao|chalo))"
CLICK = rf"(?:(?:click|tap|press) {DO}|click|tap)"
WRITE = rf"(?:likh(?:o|iye|na)|likh ?(?:do|de|dena|dijiye)|type {DO})"
FIND = rf"(?:search {DO}|dh(?:u|oo)n(?:d|dh)(?:o|na|iye)|dh(?:u|oo)n(?:d|dh) ?(?:do|de)|khojo|khoj ?do|search|dekho|dikhao|dikha ?do)"
FINDS = rf"(?:search {DO}|dh(?:u|oo)n(?:d|dh)(?:o|na|iye)|dh(?:u|oo)n(?:d|dh) ?(?:do|de)|khojo|khoj ?do|search)"
PLAY = rf"(?:chala(?:o|na|iye)|chala ?(?:do|de)|baja(?:o|na|iye)|baja ?(?:do|de)|play {DO}|laga(?:o|na|iye)|laga ?(?:do|de)|sunao|suna ?do)"
PLACES = "|".join(sorted({*SEARCH, "spotify"}, key=len, reverse=True))
FILLER = {"zara", "jara", "please", "plz", "pls", "bhai", "bhaiya", "yaar", "yar", "jaldi", "thik", "theek", "accha", "acha", "achha", "ab", "haan", "han", "sun", "suno",
          "arre", "are", "oye", "se", "mujhe", "mereko", "mere", "liye", "ek", "baar", "phirse", "na"}
NUMBERS = {"do": "2", "teen": "3", "chaar": "4", "char": "4", "paanch": "5", "panch": "5", "chhe": "6", "saat": "7", "aath": "8", "nau": "9",
           "das": "10", "pandrah": "15", "bees": "20", "tees": "30"}
# Common ways to type the same word.
SPELL = {"kro": "karo", "kr": "kar", "krdo": "kardo", "krde": "karde", "krna": "karna", "karro": "karo", "karoo": "karo", "kardena": "kardena", "khlo": "kholo",
         "kholdo": "kholdo", "bnd": "band", "bandh": "band", "mt": "mat", "mut": "mat", "nhi": "nahi", "nahin": "nahi", "awaz": "awaaz", "aawaz": "awaaz", "aawaaz": "awaaz",
         "avaaz": "awaaz", "gana": "gaana", "gane": "gaane", "jyada": "zyada", "zyaada": "zyada", "jada": "zyada", "niche": "neeche", "nichey": "neeche", "uper": "upar", "oopar": "upar",
         "batado": "bata", "dikhado": "dikhado", "yt": "youtube", "wapis": "wapas", "vapas": "wapas", "ss": "screenshot", "screen-shot": "screenshot", "tej": "tez",
         "dhima": "dheema", "dheemi": "dheema", "thodi": "thoda", "thori": "thoda", "thora": "thoda", "dheere": "dheema", "time": "time", "roshni": "brightness", "sound": "volume", "aawaj": "awaaz", "me": "mein", "mei": "mein", "pr": "par", "or": "or"}
# "mat kholo", "send mat karo": an order not to do something. It must never reach the parts that act without a model.
NOT = re.compile(r"\b(?:mat|nahi)\b")
VOL, SONG = r"(?:volume|awaaz)", r"(?:gaana|gaane|song|songs)"
NEECHE, UPAR = r"(?:neeche|niche|nichey)", r"(?:upar|uper|oopar)"

FIXED = [(re.compile(p), e) for p, e in [
    (rf"(?:sabse|bilkul|ekdum) {UPAR}(?: (?:scroll {DO}|jao))?", "scroll to the top"),
    (rf"(?:sabse|bilkul|ekdum) {NEECHE}(?: (?:scroll {DO}|jao))?", "scroll to the bottom"),
    (rf"(?:thoda )(?:sa )?{NEECHE}(?: (?:scroll )?(?:{DO}|jao))?", "scroll down a little"),
    (rf"(?:thoda )(?:sa )?{UPAR}(?: (?:scroll )?(?:{DO}|jao))?", "scroll up a little"),
    (rf"(?:page |screen )?{NEECHE}(?: (?:scroll )?(?:{DO}|jao))|(?:scroll )(?:{NEECHE})(?: {DO})?|scroll {DO}|{NEECHE} scroll", "scroll down"),
    (rf"(?:page |screen )?{UPAR}(?: (?:scroll )?(?:{DO}|jao))|(?:scroll )(?:{UPAR})(?: {DO})?|{UPAR} scroll", "scroll up"),
    (r"(?:wapas|peeche|piche)(?: jao| chalo)", "go back"), (r"aage(?: jao| badho)", "go forward"),
    (rf"(?:refresh|reload) {DO}", "refresh"), (rf"save {DO}", "save"), (rf"copy {DO}", "copy"), (rf"paste {DO}", "paste"),
    (rf"undo {DO}", "undo"), (rf"(?:sab|sab kuch|sabko) select {DO}", "select all"),
    (rf"(?:naya|nayi|ek naya|new) tab(?: {OPEN})?", "new tab"), (rf"(?:naya|nayi|nai|new) window(?: {OPEN})?", "new window"),
    (rf"(?:(?:yeh|ye|is|iss) )?(tab|window) (?:ko )?(?:band|close) {DO}", "close {0}"), (rf"zoom (in|out)(?: {DO})?", "zoom {0}"),
    (r"(?:enter|return) (?:dabao|daba ?do|maro)", "press enter"),
    (rf"(?:{VOL} )(?:ko )?(?:full|poora|pura)(?: {DO})?|full {VOL}(?: {DO})?", "volume 100"),
    (rf"(?:{VOL} )(?:ko )?(\d{{1,3}})(?: ?%| percent)?(?: (?:pe|par))?(?: {DO})?", "volume {0}"),
    (rf"(?:thoda |aur )*{VOL} (?:thoda |aur |ko )*(?:badha(?:o|iye)?|badha ?(?:do|de)|tez(?: {DO})?|zyada(?: {DO})?|upar(?: {DO})?|up(?: {DO})?)|(?:thoda )?tez {DO}", "volume up"),
    (rf"(?:thoda |aur )*{VOL} (?:thoda |aur |ko )*(?:kam|ghatao|ghata ?do|dheema|neeche|down)(?: {DO})?|(?:thoda )?dheema {DO}", "volume down"),
    (rf"(?:{VOL} )?(?:mute|band|bandh) {DO}(?= *$)|{VOL} (?:mute|band|off)(?: {DO})?|mute {DO}", "mute"),
    (rf"{VOL} (?:chalu|on|wapas)(?: {DO})?|unmute {DO}", "unmute"),
    (rf"(?:screen (?:ki )?)?brightness (?:thoda |aur )*(?:badha(?:o|iye)?|badha ?(?:do|de)|tez(?: {DO})?|zyada(?: {DO})?|up(?: {DO})?)", "brightness up"),
    (rf"(?:screen (?:ki )?)?brightness (?:thoda |aur )*(?:kam|ghatao|ghata ?do|dheema|down)(?: {DO})?", "brightness down"),
    (rf"dark mode(?: {OPEN}| laga ?(?:o|do|de)| {DO})?", "dark mode on"), (rf"light mode(?: {OPEN}| laga ?(?:o|do|de)| {DO})?|dark mode (?:band|off|hatao)(?: {DO})?", "light mode on"),
    (rf"(?:pause|play|resume|stop)(?: the| this)? (?:video|audio|{SONG}|music)|(?:video|audio|{SONG}|music) (?:ko )?(?:pause|play|stop)(?: {DO})?", "pause the music"),
    (rf"(?:{SONG}|music) (?:{PLAY}|{DO})|(?:{SONG}|music) (?:roko|rok ?do|band {DO}|pause {DO}|band)", "pause the music"),
    (rf"(?:agla|agli|next) (?:{SONG}|track)(?: {PLAY}| {DO})?|{SONG} (?:badlo|badal ?do|change {DO}|skip {DO})", "next song"),
    (rf"(?:pichla|pichli|previous|pehle wala) (?:{SONG}|track)(?: {PLAY}| {DO})?", "previous song"),
    (rf"(?:screen (?:ka )?)?screenshot (?:lo|le ?lo|le|lena|khich(?:o|lo)|kheench(?:o|lo)|nikalo|{DO})", "take a screenshot"),
    (rf"(?:screen|mac|laptop|computer) (?:ko )?lock {DO}|lock {DO}", "lock the screen"),
]]
# {n} is the text as it was said; {n!} is a name to look up.
SHAPED = [(re.compile(p), e) for p, e in [
    (rf"(send|submit|cancel|next|ok|delete|login|sign in|continue|share|print|play|pause) (?:{DO}|dabao)", "click {0}"),
    (rf"whatsapp (?:pe|par|mein) (.+?) ko (?:message {DO}|bhejo|bolo|likho|bol ?do|likh ?do) (?:ki|ke) (.+)", "message {0} on whatsapp saying {1}"),
    (rf"(.+?) ko whatsapp (?:pe|par|mein)? ?(?:message {DO}|{DO}|message bhejo|bolo|likho) (?:ki|ke) (.+)", "message {0} on whatsapp saying {1}"),
    (rf"(.+?) ko slack (?:pe|par) (?:message {DO}|message bhejo|bolo|likho) (?:ki|ke) (.+)", "message {0} on slack saying {1}"),
    (r"(?:mujhe )?yaad dila(?:na|o|do|dena| do| dena) (?:ki |ke )?(.+)", "remind me to {0}"),
    (r"(?:naya|nayi|new|ek naya) (folder|document|file|message|email|event|page) (?:bana(?:o|na)|bana ?(?:do|de|lo)|chahiye|kar ?(?:o|do))", "new {0}"),
    (r"(?:aaj (?:ka )?|kal (?:ka )?)?(?:(.+?) (?:ka|mein|me) )?(?:mausam|weather)(?: aaj)?(?: (?:kaisa|kesa|kya))?(?: hai| rahega)?(?: batao| dikhao)?", "weather in {0}"),
    (rf"(\d{{1,3}}) (?:minute|min|minutes) (?:ka |ke liye )?(?:timer|alarm)(?: {PLAY}| {DO}| set {DO})?|(?:timer|alarm) (\d{{1,3}}) (?:minute|min|minutes) (?:ka )?(?:{PLAY}|{DO}|set {DO})|(?:timer|alarm) (?:{PLAY}|{DO}|set {DO}) (\d{{1,3}}) (?:minute|min|minutes)(?: ka| ke liye)?", "set a timer for {0} minutes"),
    (rf"(?:kal )?(?:subah |savere )(\d{{1,2}}) baje (?:ka )?(?:ka )?alarm(?: {PLAY}| set {DO}| {DO})?", "set an alarm for {0} am"),
    (rf"(?:kal )?raat (?:ko )?(12|0?[1-4]) baje (?:ka )?alarm(?: {PLAY}| set {DO}| {DO})?", "set an alarm for {0} am"),
    (rf"(?:kal )?(?:shaam |sham |raat |dopahar )(?:ko )?(\d{{1,2}}) baje (?:ka )?alarm(?: {PLAY}| set {DO}| {DO})?", "set an alarm for {0} pm"),
    (rf"(?:kal )?(\d{{1,2}}) baje (?:ka )?alarm(?: {PLAY}| set {DO}| {DO})?", "set an alarm for {0}"),
    (r"(?:wifi|wi-fi) (?:band|off)(?: kar\w*| do)*", "turn off wifi"), (r"(?:wifi|wi-fi) (?:chalu|on)(?: kar\w*| do)*", "turn on wifi"),
    (r"bluetooth (?:band|off|chalu|on|connect)(?: kar\w*| do)*", "turn on bluetooth"),
    (r"(?:mac|laptop|computer) (?:ko )?(restart|shutdown|shut down|sleep)(?: kar\w*| do)*", "{0} the mac"),
    (r"(?:mac|laptop|computer) (?:ko )?band(?: kar\w*| do)+", "shut down the mac"),
    (rf"(downloads|desktop|documents|pictures|trash)(?: folder| wala folder)? (?:{OPEN}|mein jao)", "open {0} folder"),
    (rf"(.+?) (?:app )?(?:band|quit|exit) {DO}", "quit {0!}"),
    (rf"(?:naya |nayi |new )?note (?:bana(?:o|na)|bana ?(?:do|lo)|{DO}|likho) (?:ki |ke )?(.+)", "take a note {0}"),
    (rf"(?:spotify) (?:pe|par|mein) (.+?) {PLAY}", "play {0} on spotify"),
    (rf"({PLACES}) (?:pe|par|mein) (.+?) (?:ko )?(?:{FIND}|{PLAY})", "search {0!} for {1}"),
    (rf"(.+?) (?:ko )?({PLACES}) (?:pe|par|mein) {FIND}", "search {1!} for {0}"),
    (rf"(?:google|net|internet|web) (?:pe|par|mein) (.+?) (?:ko )?{FIND}", "search the web for {0}"),
    (rf"(.+?) (?:ko )?(?:google {DO}|{FINDS})", "search the web for {0}"),
    (rf"(?:{SONG} )?(.+?) (?:ke |ka |ki )?{SONG} {PLAY}", "search youtube for {0} songs"),
    (rf"(.+?) (?:type karo|{WRITE})", "type {0}"), (rf"(?:type karo|{WRITE}) (.+)", "type {0}"),
    (rf"(.+?)(?: button| wale button)? (?:pe|par) {CLICK}", "click {0!}"), (r"(.+?) (?:dabao|daba ?do)", "press {0!}"),
    (r"(.+?) (?:kahan|kaha|kidhar) (?:hai|he|h)", "where is {0!}"),
    (rf"(.+?) (?:ko )?{OPEN}", "open {0!}"), (rf"{OPEN} (.+)", "open {0!}"),
]]
_MAKE = re.compile(r"\b(?:shayari|kavita|poem|kahani|story|email|mail|letter|chitthi|essay|nibandh|paragraph|message|summary|jawab|reply|speech|caption|joke|"
                   r"code|function|list)\b|शायरी|कविता|कहानी|चिट्ठी|निबंध|जवाब|संदेश", re.I)
_DEVANAGARI = re.compile(r"[\u0900-\u097f]")
_SPLIT = re.compile(r" (?:aur phir|aur uske baad|uske baad|phir|fir|aur) ")
# A command inside text that was meant to be typed or searched.
_HIDDEN = re.compile(rf"\b(?:kholo|khol|kholna|chalu|{DO[3:-1]}|likho|dabao|{NEECHE[3:-1]}|{UPAR[3:-1]}|jao|dhundo|khojo|chalao|bajao|kahan|yaad|bhejo|bolo|daba)\b")
_MARK = re.compile(rf"{_HIDDEN.pattern}|\b(?:khol ?do|kholde|kholdo|kholiye|karde|dikhao|dikhado|dikha|badhao|badha|ghatao|lagao|laga|sunao|roko|rok|banao|bana|batao|bata|"
                   r"likhna|likhdo|likh|mat|nahi|kitna|kitni|kitne|kaise|kya|hai|hain|mein|mujhe|namaste|aaj|accha|theek|lo|gaana|gaane|awaaz|band|zyada|dheema|apna|mera|meri|"
                   r"kaun|kab|kyu|kyun|kaisa|raha|rahe|rahi|chahiye|wala|wali)\b")
_SOUNDS = dict(zip("कखगघचछजझटठडढणतथदधनपफबभमयरलवशषसहङञ", "kkggccjjttddnttddnpfbbmyrlvssshnn", strict=True))
CHANGING = set(["yeh", "ye", "yah", "ise", "isko", "is", "iska", "woh", "wo", "voh", "use", "usko", "uska", "aaj", "kal", "abhi", "agla", "agli", "pichla", "pichli", "naya", "nayi", "kya", "kaun", "kitne", "kitna", "kitni", "kab", "kahan", "kyun", "kyu", "kaise", "batao", "bata", "padho", "padh", "jawab", "reply", "यह", "ये", "इस", "इसे", "इसको", "इसका", "वह", "वो", "उस", "उसे", "उसको", "आज", "कल", "अभी", "अगला", "अगली", "पिछला", "पिछली", "नया", "नई", "क्या", "कौन", "कितने", "कितना", "कितनी", "कब", "कहाँ", "कहां", "क्यों", "कैसे", "बताओ", "बता", "पढ़ो", "जवाब"])


def is_hindi(text: str) -> bool:
    if _DEVANAGARI.search(text):
        return True
    words = re.findall(r"[a-z'-]+", text.lower())
    hits = _MARK.findall(" ".join(SPELL.get(w, w) for w in words if w not in {"me", "sound"}))
    # "band", "mat", "lo" and "main" are also English words, so one of them alone in a longer sentence is not enough.
    return bool(hits) and not (len(hits) == 1 and hits[0] in {"band", "mat", "lo", "hai"} and len(words) > 3)


def changes(request: str) -> bool:
    """True if the request means something else on another day or another screen, so it must not be replayed."""
    return any(w.strip(".,!?।").lower() in CHANGING for w in request.split())


def sound(word: str) -> str:
    """The consonants, roughly as heard: क्रोम and Chrome are both 'krm', यूट्यूब and YouTube both 'ytb'."""
    if _DEVANAGARI.search(word):
        word = word.replace("\u093c", "").replace("\u094d\u092f", "")  # the y in यूट्यूब is barely heard
        out = "".join(_SOUNDS.get(c, "n" if c == "\u0902" else " " if c == " " else "") for c in word)
    else:
        out = word.lower()
        for a, b in (("tion", "sn"), ("chr", "kr"), ("sch", "sk"), ("ck", "k"), ("ph", "f"), ("sh", "s"), ("th", "t"), ("wh", "v"),
                     ("ch", "\x01"), ("c", "k"), ("\x01", "c"), ("q", "k"), ("w", "v"), ("z", "j"), ("x", "ks")):
            out = out.replace(a, b)
        out = re.sub(r"(?<=\w)y\b|[aeiou]|[^a-z ]", "", out)
    out = re.sub(r"(?<=[^ ])h", "", out)
    return re.sub(r"(.)\1+", r"\1", re.sub(r" +", " ", out).strip())


_VERB = r"(?:khol|likh|kar|bhej|chala|baja|daba|ja|hata|band|delete|send|dikha|laga|bana|bol|kaat|mita)\w*"


def _dont(words: list[str]) -> list[str]:
    """"chrome na kholo" is an order not to open it. "kholo na" is only a polite "do open it"."""
    return ["mat" if w.lower() in {"na", "न", "ना"} and n + 1 < len(words) and re.fullmatch(_VERB, words[n + 1], re.I) and words[n + 1] != "jaane" else w
            for n, w in enumerate(words)]


def _latin(request: str) -> str:
    bare = [t.strip(".,!?;।") for t in request.split()]
    return " ".join(_dont([SPELL.get(w, w) for w in (WORDS.get(t, t).lower() for t in bare) if w]))


def to_english(request: str, names: list[str] = ()) -> str | None:
    """The same request in plain English, or None if it is not Hindi or not certain."""
    if not is_hindi(request):
        return None
    if NOT.search(_latin(request)):
        return None
    said, latin, where, tokens = [], [], [], request.replace("।", " ").split()
    for at, token in enumerate(tokens):
        bare = token.strip(".,!?;")
        plain = WORDS.get(bare, bare)
        plain = SPELL.get(plain.lower(), plain)
        if plain.lower() in FILLER:
            continue
        where.append(at)
        said.append(bare if token != bare and plain != bare else token.rstrip("।"))
        latin.append(plain if _DEVANAGARI.search(plain) else plain.lower())
    if {"timer", "alarm"} & set(latin):
        for i, w in enumerate(latin):
            # "do" is two only before a unit: at the end of "laga do" it is the verb.
            if w in NUMBERS and (w != "do" or latin[i + 1:i + 2] and latin[i + 1] in {"minute", "min", "minutes", "baje"}):
                latin[i] = NUMBERS[w]  # only the reading: what is typed or sent stays as said
    whole = " ".join(latin)
    if NOT.search(whole):
        return None
    # Text to write or search may contain "aur" itself. So cut in as many places as still make sense, then in fewer.
    cuts = [m.span() for m in _SPLIT.finditer(whole)][:6]
    for size in range(len(cuts), -1, -1):
        for chosen in combinations(cuts, size):
            starts, ends = [0, *(b for _, b in chosen)], [*(a for a, _ in chosen), len(whole)]
            pieces = [_one(whole, said, a, b, names, tokens, where) for a, b in zip(starts, ends, strict=True)]
            if all(pieces):
                return ", then ".join(pieces)
    return None


def _one(whole: str, said: list[str], start: int, end: int, names: list[str], tokens: list[str], where: list[int]) -> str | None:
    piece = whole[start:end]
    for pattern, english in FIXED:
        if m := pattern.fullmatch(piece):
            return english.format(*m.groups())
    for pattern, english in SHAPED:
        m = pattern.fullmatch(piece)
        if not m:
            continue
        if english.startswith("type") and _MAKE.search(piece):
            return None  # "ek shayari likho" asks for one to be written
        if english.startswith("type") and len(piece.split()) > 9:
            return None  # that long, it is more likely a request that was misheard than text to type
        if not m.lastindex and "{" in english:
            return "weather" if "weather" in english else None
        if re.search(r"\b(?:koi|kuch|dusr[aie]|doosr[aie]|pehl[aie]|wal[aie]|same|wahi)\b", " ".join(g or "" for g in m.groups())) and re.search(PLAY, piece):
            return None  # "koi aur gaana chalao" depends on what is playing now
        values = []
        for i in [g for g in range(1, len(m.groups()) + 1) if m.start(g) >= 0]:
            a, b = start + m.start(i), start + m.end(i)
            first = whole[:a].count(" ")
            last = first + whole[a:b].count(" ")
            # Words to be typed or sent are theirs, "mujhe" and "ek baar" included, though commands are read without them.
            own = english.startswith(("type", "take a note", "remind")) or english.startswith("message") and i == 2
            begin = where[first - 1] + 1 if own and first else where[first]
            while begin < where[first] and tokens[begin].lower().strip(",") in {"please", "plz", "pls"}:
                begin += 1
            kept = tokens[begin:where[last] + 1]
            plain_words = said[first:last + 1] if len(kept) == last - first + 1 else kept
            values.append((" ".join(plain_words), m[i]))
        out = english
        for i, (original, plain) in enumerate(values):
            if f"{{{i}!}}" in out:
                name = _name(plain, names)
                if name is None:
                    return None
                out = out.replace(f"{{{i}!}}", name)
            else:
                if _HIDDEN.search(plain):
                    return None  # another command is hiding in the text
                text = original.strip().strip("\"“”")
                if english.startswith("set "):
                    text = NUMBERS.get(text.lower(), text)
                if len(m.groups()) == 1 and english.startswith("type"):
                    text = f"“{text}”"
                out = out.replace(f"{{{i}}}", text)
        if out.startswith("set an alarm") and piece.startswith("kal "):
            out += " tomorrow"  # an alarm for "kal" is never for yesterday, and must not ring today
        return out
    return None


def _name(spoken: str, names: list[str]) -> str | None:
    """A name in Latin letters is kept. One in Devanagari must sound like exactly one app or site we know."""
    spoken = re.sub(r"^(?:mera|meri|mere) | (?:app|ko)$", "", spoken)
    if not _DEVANAGARI.search(spoken):
        return spoken
    wanted = sound(spoken)
    if len(wanted) < 2:
        return None
    known = {n.lower(): n for n in [*names, *SITES]}
    hits = {n for n in known if sound(n) == wanted or sound(n).endswith(" " + wanted)}
    exact = {n for n in hits if sound(n) == wanted}
    hits = exact or hits
    return known[hits.pop()] if len(hits) == 1 else None


_DO_NOT = re.compile(rf"(?:.{{0,60}} )?(?:mat|nahi) (?:{_VERB})(?: {DO}| do| de| dena| hai)?|(?:please )?(?:don'?t|do not|never) (?!save\b|disturb).{{2,60}}|(?:leave|let) it(?: be)?|rehne do|rehne de|chhodo|chodo|chhod do", re.I)
_BUT = re.compile(r"\b(?:aur|phir|but|and|par|lekin|instead|just|balki|sirf|then)\b|,", re.I)


def refused(request: str) -> bool:
    """True for "chrome mat kholo" and "don't send it": nothing should happen. Longer ones, with a "but", need a model."""
    request = re.sub(r"^(?:no|nope|nahi|please|arre|wait|नहीं)[\s,]+", "", request.strip(), flags=re.I)
    if re.search(r",\s*\S+\s+\S+", request) or re.match(r"(?:never ?mind|rehne do|leave it|chhodo)[\s,]+\S+\s+\S+", request, re.I):
        return False  # something else is wanted after the comma
    plain = _latin(request)
    return bool(_DO_NOT.fullmatch(plain)) and not _BUT.search(plain)


def negated(request: str) -> bool:
    plain = _latin(request)
    return bool(re.search(r"\b(?:nahi|don'?t|do not|never)\b", plain) or re.search(rf"\bmat {_VERB}|\b{_VERB} mat\b", plain))
