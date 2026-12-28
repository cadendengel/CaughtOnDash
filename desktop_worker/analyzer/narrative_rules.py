"""The last check on a model's free-text video summary before it is published.

The model may speak of the road, the light and the weather only; what else was in
view comes from the detector (detection.in_view). clean(text) strips the model's
formatting and drops every sentence that breaks a rule below. A sentence is dropped whole, never edited to make it safe. The word
lists lean strict: losing a harmless sentence is fine, publishing a forbidden one
is not. They cannot catch every paraphrase.
"""
import re
import unicodedata

MIN_SENTENCES = 1
MAX_SENTENCES = 2

_PERSON_NOUN = (r'(?:person|people|pedestrians?|cyclists?|drivers?|bicyclists?|bikers?|motorcyclists?|riders?'
                r'|passengers?)')
_COLOUR = r'(?:black|white|brown|yellow|red|blue|green|gr[ae]y|orange|pink|purple|tan|beige|dark|light|bright)'
_VEHICLE = (r'(?:car|truck|van|suv|sedan|vehicle|pickup|hatchback|coupe|wagon|bus|taxi|lorry|minivan|jeep'
            r'|bike|bicycle|motorcycle|scooter)')

# Older buildings and young trees are harmless. The age words are banned in the
# person rule, and only the scenery phrases below are exempt: people can be
# described in too many ways to list. 'young' is exempt for plants only.
_PLANT = r'(?:tree|sapling|plant|hedge|bush|shrub|palm|oak|pine)'
_STRUCTURE = (r'(?:building|house|home|block|shop|store|storefront|church|bridge|tunnel|wall|fence|garage|barn'
              r'|warehouse|street|road|neighbou?rhood|district|area|guard[- ]?rail|' + _VEHICLE + r')')
_SCENERY_KIND = (r'(?:' + _COLOUR + r'|brick|stone|wooden|wood|concrete|apartment|residential|commercial|industrial'
                 r'|office|school|city|town|street|roadside|delivery|police|pickup|model|parked|small|large|low|tall'
                 r'|(?:two|three|four|multi)[- ]stor(?:e?y|ied)|palm|oak|pine|fruit|leafy|bare)')
_GROUP_OF = r'(?:(?:group|row|line|cluster|block)s? of )?'
# A singular noun may start a person's title ('older truck driver'), so only
# these words may follow it. After a plural a title is rare.
_AFTER_ONE = (r'(?=[.,;:!?)]|$| (?:is|was|has|in|on|at|by|with|near|beside|behind|ahead|to|from|that|which|stands|sits'
              r'|waits|passes|turns|stops|slows|moves|drives|travels|pulls|crosses|follows|merges|approaches|enters'
              r'|appears|comes|goes|runs|parked)\b)')
_AFTER_MANY = r"(?![-'\w])(?! of\b| \w+(?:er|or|ist|ent|ant)s?\b)"


def _aged_scenery(age: str, noun: str) -> list[str]:
    """Patterns whose first group ends right before a harmless age word."""
    kinds = r'(?:' + _SCENERY_KIND + r' ){0,3}'
    many = noun + r'e?s'
    look = r'(?:is|are|looks?|appears?) (?:(?:very|quite|fairly|rather|much|both|all|also|relatively) ){0,2}'
    return [
        # 'older brick buildings'
        r'(\b)' + age + r'(?= ' + _GROUP_OF + kinds + r'(?:' + many + _AFTER_MANY + r'|' + noun + _AFTER_ONE + r'))',
        # 'The buildings are older.' The noun must open the sentence: in 'The
        # driver of the red car is older' the person is the subject.
        r'(^(?:(?:the|these|those|this|that|some|many|most|all|both|several) )?' + kinds + noun + r'(?:e?s)? ' + look
        + r')' + age + r'(?=[.,;!?]|$)(?!.*\b(?:so|as|like|too)\b)',
        # 'past trees that are young', but not 'people near the trees that are young'
        r'((?:^|\b(?:past|pass|passes|passing|has|have|there are|lined with|lined by|(?:row|line|group)s? of) )'
        r'(?:(?:the|some|many|several) )?' + kinds + many + r' (?:that|which) ' + look + r')' + age + r'\b(?!-)',
    ]


_AGED_SCENERY = [re.compile(pattern, re.IGNORECASE) for pattern in [
    *_aged_scenery(r'(?:older|young|younger)', _PLANT), *_aged_scenery(r'older', _STRUCTURE)]]

# Running a light or a stop sign. 'red' must be a light or end the phrase, so
# that 'drives through a red brick tunnel' stays.
_RUN = r'(?:ran|run|runs|running|blew|blows|blowing|jump(?:s|ed|ing)?)(?: straight| right)?(?: through| past)?'
_PASS = (r'(?:drives?|drove|driving|goes|go|going|went|speeds?|sped|speeding|passes|passed|passing'
         r'|rolls?|rolled|rolling)(?: straight| right)? through')
_STOP = r'(?:red(?:[- ](?:traffic[- ])?(?:light|signal)s?\b|(?![- ]?\w))|stop[- ]signs?)'

# The first rule that matches names the sentence in the log, so 'hit-and-run' is
# listed under crime, ahead of the 'hit' under crash.
_WORDS = {
    'plate': [
        r'(?:number|licen[cs]e)?[- ]?plates?', r'registration', r'licen[cs]e (?:number|no)', r'tags?',
    ],
    'person': [
        # Sex
        r'man|men|woman|women|males?|females?|\w*boys?|\w*girls?|guys?|lady|ladies|gentlem[ae]n',
        r'couple(?! of)',
        r'he|she|him|her|his|hers|himself|herself|mother|father|mom|mum|dad',
        r'\w+(?:man|men|woman|women)(?<!human)(?<!german)(?<!roman)',
        # Age
        r'child|children|kids?|baby|babies|toddlers?|infants?|teens?|teenagers?|teenaged?',
        r'adults?|seniors?|elderly|older|young|younger|youths?|juveniles?|minors|schoolchildren|schoolkids?',
        r'middle[- ]aged|aged|years?[- ]old|in (?:his|her|their) (?:\d0s|twenties|thirties|forties|fifties)',
        r'old(?= ' + _PERSON_NOUN + r')|(?:tall|short|large|big|small|heavy)(?= ' + _PERSON_NOUN + r')',
        # Looks
        r'tall|heavy[- ]?set|overweight|obese|skinny|slim|slender|stocky|muscular|bald|balding',
        r'beard(?:ed)?|mou?stache|hair|\w*[- ]?haired|blonde?|brunette|redhead(?:ed)?|tattoo(?:s|ed)?',
        r'(?:sun|eye)?glasses|faces?(?! (?:forward|ahead|towards?|the|away|oncoming))|faced|facial|skin(?:ned)?|complexion|attractive|disabled|wheelchairs?',
        # Clothing
        r'wear(?:s|ing)?|wore|worn|dressed|cloth(?:es|ing|ed)|outfits?|uniform(?:s|ed)?|attire',
        r'\w*shirts?|jackets?|coats?|hoodies?|hooded|sweaters?|pants|trousers|jeans|shorts|skirts?|dress|suits?',
        r'vests?|hats?|caps?|helmets?|backpacks?|shoes|boots|sneakers|gloves|scarf|scarves|masks?|masked',
        _COLOUR + r' tops?',
        _PERSON_NOUN + r' (?:\w+ )?in (?:an? |the )?(?:(?:dark|light|bright)[- ])?' + _COLOUR
        + r'\b(?![- ](?:\w+ )?' + _VEHICLE + r')',
        # Ethnicity
        _COLOUR + r' ' + _PERSON_NOUN,
        r'asians?|africans?|caucasians?|hispanics?|latin[oax]s?|arabs?|arabic|indians?|chinese|japanese',
        r'koreans?|mexicans?|europeans?|middle[- ]eastern|ethnic(?:ity)?|race|racial|nationality',
        r'foreign(?:er|ers)?|immigrants?|muslims?|jewish|sikhs?|turbans?|hijabs?',
        # Intent and state of mind
        r'intend(?:s|ed|ing)?|intent(?:s|ion|ions|ional|ionally)?|deliberate(?:ly)?|purpose(?:ly|fully)?',
        r'wants?|wanted|wanting|tries|tried|trying|attempt(?:s|ed|ing)?|aims?|aiming|plans?|planning',
        r'decid(?:es?|ed|ing)|refus(?:es?|ed|ing)|ignor(?:es?|ed|ing)|(?:un)?aware|notic(?:es?|ed|ing)',
        r'aggressive(?:ly)?|angry|angrily|anger(?:ed)?|rage|upset|frustrat\w+|nervous(?:ly)?|confused',
        r'impatient(?:ly)?|hesitat\w+|determined|distract\w+|drunk|intoxicated|impaired|drowsy|sleepy',
        r'phones?|texting|yell(?:s|ed|ing)?|shout\w*|gestur\w+',
    ],
    'fault': [
        r'(?:at )?faults?|blam(?:es?|ed|ing)|responsib(?:le|ility)|liab(?:le|ility)|guilty|culpable',
        r'illegal(?:ly)?|unlawful(?:ly)?|laws?|violat\w+|offen[cs]es?|infractions?',
        r'reckless(?:ly|ness)?|careless(?:ly|ness)?|negligen(?:t|tly|ce)|dangerous(?:ly)?|unsafe(?:ly)?',
        r'speeding|tailgat\w+|brake[- ]?check\w*|wrong[- ](?:way|side|lane)',
        r'cut(?:s|ting)? (?:\w+ ){0,2}?(?:off|in|into|across)',
        r'(?:did|does|do)(?: not|n\'t) (?:yield|stop|signal|indicate|slow|look|give way)',
        r'never (?:yields?|stops?|signals?|slows?)',
        r'fail(?:s|ed|ing)? to|without (?:signal(?:l?ing)?|indicating|stopping|yielding|looking)',
        r'mistakes?|should(?: not|n\'t)? have',
        _RUN + r' (?:an? |the )?' + _STOP,
        _PASS + r' (?:an? |the )?' + _STOP,
        _RUN + r' (?:an? |the )(?:traffic )?(?:light|signal)s?',
        r'through (?:\w+ ){0,3}(?:at|on|despite|against) (?:an? |the )?red',
        r'on (?:an? |the )?red(?![- ]?\w)',
        r'red[- ]light (?:runner|running|violation)|against (?:an? |the )?red',
    ],
    'crime': [
        r'theft|thief|thieves|steal(?:s|ing)?|stole|stolen|rob|robs|robbed|robbing|robbers?|robbery|robberies',
        r'burgl\w+|loot(?:s|ed|ing|ers?)?|shoplift\w*|car[- ]?jack\w*|hi[- ]?jack\w*|kidnap\w*|abduct\w*',
        r'assault(?:s|ed|ing)?|attack(?:s|ed|ing|ers?)?|punch(?:es|ed|ing)?|kick(?:s|ed|ing)?|fight(?:s|ing)?',
        r'violen(?:t|tly|ce)|murder\w*|kill(?:s|ed|ing|er|ers)?|shoot(?:s|ing|er|ers)?|shot|shots',
        r'weapons?|guns?|gunm[ae]n|knife|knives|armed|drugs?|smuggl\w+|trespass\w*|harass\w*|threaten\w*',
        r'vandal\w*|br(?:eaks?|oke|oken|eaking)[- ]?in(?:to)?',
        r'br(?:eaks?|oke|oken|eaking) (?:\w+ ){0,2}?(?:window|windows|glass|mirror)',
        r'(?:tak(?:es?|ing|en)|took) (?:\w+ ){0,2}?(?:bag|purse|wallet|package|parcel)',
        r'(?:speeds?|sped|speeding) (?:away|off)|(?:leaves?|left|leaving|from) the scene',
        r'hit[- ]and[- ]run|flee(?:s|ing)?|fled|escap(?:es?|ed|ing)|chas(?:es?|ed|ing)|pursuit',
        r'crimes?|criminals?|suspects?|suspicious(?:ly)?|victims?|perpetrators?|offenders?|arrest(?:s|ed|ing)?',
    ],
    'crash': [
        r'crash(?:es|ed|ing)?|collisions?|collid(?:es?|ed|ing)|accidents?|accidental(?:ly)?',
        r'impact(?:s|ed|ing)?|hit|hits|hitting|struck|strikes?|striking|rear[- ]?end(?:s|ed|ing)?',
        r'near(?:ly)?[- ]?miss(?:es|ed|ing)?|narrowly|close call|to avoid|avoid(?:s|ed|ing)?',
        r'smash(?:es|ed|ing)?|slam(?:s|med|ming)?|wreck(?:s|ed|age)?|damag(?:es?|ed|ing)|dent(?:s|ed)?|debris',
        r'(?:bump|ran|run|runs|running|plow|plough|drive|drives|drove|veer|veers|veered)(?:s|ed|ing)? into',
        r'(?:ran|run|runs|running|knock(?:s|ed|ing)?|mow(?:s|ed|ing)?) (?:\w+ ){0,2}?(?:over|down)',
        r'(?:falls?|fell|fallen|falling) (?:off|over|down|from)|pil(?:es?|ed|ing)[- ]?up',
        r'rams|rammed|ramming|total(?:l)?ed|swerv\w+|to miss|skid\w*|spins? out|spun|spinning out',
        r'bumped|bumping|bumps? (?:into|the|a|an|another)|clips (?:into|the|a|an|its|another)|clipping',
        r'(?:in|into) contact|emergency (?:crews?|services?|responders?|workers?)|paramedics?|first responders?',
        r'side[- ]?swip\w+|t[- ]bon(?:es?|ed|ing)|fender[- ]bender|clipped|(?:makes?|made|making) contact',
        r'roll(?:s|ed|ing)?[- ]?over|overturn(?:s|ed|ing)?|flip(?:s|ped|ping)?',
        r'injur\w+|hurt(?:s|ing)?|dead|death|fatal(?:ly|ity|ities)?',
    ],
    'unsure': [
        r'probabl[ey]|possibl[ey]|maybe|perhaps|may|might|could|(?:un)?likely|presumabl[ey]',
        r'seem(?:s|ed|ing|ingly)?|apparent(?:ly)?|appear(?:s|ed|ing)? (?:to|as|that|like)',
        r'look(?:s|ed|ing)? (?:like|as|to be)|as if|as though|suggest(?:s|ed|ing)?',
        r'thinks?|believ\w+|indicat(?:es?|ed) (?:that|a|an)',
        r'assum\w+|guess\w*|unclear|uncertain|not (?:sure|clear|certain)',
    ],
    # Harmless, but not the model's part. Last, so the rules above keep naming
    # the sentences they always did. Endings are listed: 'overpass', 'parking
    # lot', 'streetlights', 'leaves' on a tree and 'next to' must stay.
    'scope': [
        # Vehicles
        r'cars?(?! parks?\b)|trucks?|vans?|suvs?|sedans?|vehicles?|pickups?|hatchbacks?|coupes?|wagons?',
        r'convertibles?|bus|buses|taxis?|cabs?|lorry|lorries|minivans?|jeeps?|semis?|trailers?|tractors?',
        r'trams?|streetcars?|trains?|ambulances?|police|bikes?|bicycles?|motorbikes?|motorcycles?|scooters?',
        r'(?:head|tail|brake)[- ]?lights?|parked',
        r'automobiles?|autos|motorcars?|pick-ups?|rvs?|evs?|atvs?|utes?|campers?|campervans?|caravans?|motor[- ]?homes?',
        r'limousines?|limos?|hearses?|roadsters?|mopeds?|vespas?|rickshaws?|wheelers?|skateboards?|carts?|carriages?',
        r'minibus(?:es)?|coach(?:es)?|shuttles?|trolleys?|trolleybus(?:es)?|locomotives?|convoys?|motorcades?|fleets?',
        r'engines?|fire[- ]?trucks?|tankers?|transporters?|haulers?|snow[- ]?plow(?:s|ers?)?|snow[- ]?ploughs?|sweepers?',
        r'bulldozers?|excavators?|diggers?|forklifts?|cranes?|machinery|boats?|ships?|ferry|ferries',
        r'planes?(?! trees?\b)|airplanes?|aeroplanes?|aircraft|helicopters?|drones?',
        r'(?:head|tail|brake)[- ]?lamps?|idling|stationary|standstill',
        r'tuk[- ]?tuks?|rigs?|quads?|crossovers?|4x4s?|strollers?|prams?|(?:a|the) (?:plow|plough)',
        # Traffic, signals and signs
        r'traffic|congest(?:ed|ion)|busy|crowded|jam|jams|jammed|empty|deserted|oncoming',
        r'signals?|signs?|signage|stop[- ]?lights?|(?:red|green|yellow|amber)[- ]lights?|flashing',
        r'signposts?|road[- ]?signs?|street[- ]?signs?|gridlock(?:ed)?|queu(?:es?|ed|ing)|rush[- ]hour|sirens?|billboards?',
        # People and animals
        r'people|persons?|pedestrians?(?! (?:crossing|bridge|walkway)s?\b)|cyclists?|bicyclists?|bikers?',
        r'motorcyclists?|drivers?|riders?|passengers?|someone|somebody|anyone|everyone|crowds?|workers?',
        r'officers?|animals?|dogs?',
        r'motorists?|commuters?|travell?ers?|truckers?|chauffeurs?|crews?|teams?|staff|labou?rers?|builders?',
        r'(?<!single[- ])(?<!multi[- ])(?<!multi)famil(?:y|ies)(?! (?:homes?|houses?|housing)\b)|residents?|locals',
        r'neighbou?rs?|citizens?|folks?|humans?|individuals|an individual|nobody|no one|everybody|anybody',
        r'groups?(?! of (?:\w+ )?(?:trees|bushes|buildings|houses|homes|shops|clouds)\b)',
        r'shoppers?|customers?|vendors?|tourists?|visitors?|students?|pupils?|players?|bystanders?|onlookers?',
        r'spectators?|audiences?|joggers?|runners?|hikers?|walkers?|skaters?|skateboarders?|protest[eo]rs?|marchers?',
        r'cops?|guards?(?![- ]?rails?\b)|soldiers?|fire[- ]?fighters?|medics?',
        r'cats?(?!\'?s?[- ]eyes?\b)|horses?|cows?|cattle|sheep|deer|birds?|livestock|wildlife|pets?',
        r'fans|figures?|friends?|mobs?|performers?|collectors?|(?:road|other) users?|part(?:y|ies)',
        # Events
        r'parades?|processions?|protest(?:s|ed|ing)?|demonstrations?|march(?:es|ed|ing)|festivals?|carnivals?',
        r'marathons?|celebrat(?:es?|ed|ing|ions?)|concerts?|weddings?|funerals?|fireworks?|events?|incidents?',
        r'emergency|emergencies|evacuat(?:es?|ed|ing|ions?)|explosions?|explod(?:es?|ed|ing)',
        r'fires?(?! (?:hydrants?|stations?|escapes?|lanes?)\b)|burn(?:s|ed|ing|t)?|flames?|ablaze|blaz(?:es?|ing)|smoke',
        r'(?:takes?|taking|took) place|unfold(?:s|ed|ing)?|gather(?:s|ed|ing)?|rid(?:es?|ing)|rode',
        r'rally|rallies|ceremony|ceremonies|collaps(?:es?|ed|ing)|falls(?! (?:on|onto)\b)',
        # Movement and change
        r'mov(?:es?|ed|ing|ements?)|driv(?:es?|en|ing)|drove|travel(?:s|l?ed|l?ing)?|stop(?:s|ped|ping)?',
        r'turn(?:s|ed|ing)?|(?<!mountain )pass|pass(?:es|ed|ing)|merg(?:es?|ed|ing)|approach(?:es|ed|ing)?',
        r'follow(?:s|ed|ing)?|enter(?:s|ed|ing)?|exit(?:ed|ing)|wait(?:s|ed|ing)?|begin(?:s|ning)?|began|begun',
        r'start(?:s|ed|ing)?|chang(?:es?|ed|ing)|cross(?:es|ed)|crossing (?:the|an?)|walk(?:s|ed|ing)',
        r'accelerat(?:es?|ed|ing)|slow(?:s|ed|ing|ly)?|brak(?:es?|ed|ing)|overtak(?:es?|en|ing)|overtook',
        r'arriv(?:es?|ed|ing)|leaving|leaves (?:the|an?)|continu(?:es?|ed|ing)|proceed(?:s|ed|ing)?',
        r'pull(?:s|ed|ing)?|head(?:s|ed|ing)|goes|going|went|speeds|sped|revers(?:es?|ed|ing)',
        r'emerg(?:es?|ed|ing)|happen(?:s|ed|ing)?|occur(?:s|red|ring)?|becom(?:es?|ing)|became|gets|getting',
        # Order
        r'then|suddenly|eventually|afterwards?|meanwhile|finally|later|progress(?:es|ed|ing)?',
    ],
}
_RULES = {rule: re.compile(r'\b(?:' + '|'.join(words) + r')\b', re.IGNORECASE)
          for rule, words in _WORDS.items()}

# A run of capitals and digits, spaced out or hyphenated as a plate is written
# ('ABC 1234', 'AB-12-CDE'). Upper case only, or 'at 100' would count.
_PLATE_GROUP = r'(?:[A-Z]{1,3}|[A-Z0-9]*\d[A-Z0-9]*)'
_SPLIT_PLATE = re.compile(rf'\b{_PLATE_GROUP}(?:[- .\u00b7]{_PLATE_GROUP})+\b')

_HEADING = re.compile(r'^\s*(?:#{1,6}\s.*|\*\*[^*]+\*\*|__[^_]+__)\s*$')
_BULLET = re.compile(r'^(?:\s*(?:[-*+\u2022\u2023\u25e6\u2013\u2014]\s+|\d{1,2}[.)]\s+|>|#{1,6}\s))+')
_MARKS = re.compile(r'\*+|_+|`+|~~')
_LINK = re.compile(r'!?\[([^\]]*)\]\([^)]*\)')
_LABEL = re.compile(
    r'^\s*(?:(?:sure|certainly|okay)[!,.]\s*)?(?:here(?: is|\'s) (?:an?|the) )?(?:(?:short|brief|video|clip|dashcam|scene) )?'
    r'(?:summary|description|caption|narrative|overview|answer|output)'
    r'(?: of (?:the )?(?:video|clip|footage))?\s*:\s*', re.IGNORECASE)
_TIME = r'(?:\d{1,2}(?::\d{2}){1,2}(?:\.\d+)?|\d+(?:\.\d+)?\s?s(?:ec(?:ond)?s?)?)'
_TIMES = _TIME + r'(?:\s*(?:-|\u2013|\u2014|to)\s*' + _TIME + r')?'
# Bare seconds ('12s') only count with a bracket or a separator after them, so
# that '30 seconds later' stays a sentence.
_TIMESTAMP = re.compile(
    r'^\s*(?:[\[(]\s*' + _TIMES + r'\s*[\])]\s*[-\u2013\u2014:,]?'
    r'|\d{1,2}(?::\d{2}){1,2}(?:\.\d+)?(?:\s*(?:-|\u2013|\u2014|to)\s*' + _TIME + r')?\s*[-\u2013\u2014:,]?'
    r'|' + _TIMES + r'\s*(?:[:\u2013\u2014]|-(?=\s)))\s*', re.IGNORECASE)
_END = re.compile(r'[.!?]+["\'\u201d\u2019)\]]*(?=\s+(?![a-z])|\s*$)')
_ABBREVIATION = re.compile(r'\b(?:approx|appr|est|e\.g|i\.e|vs|st|mr|mrs|ms|dr|u\.s|ave|rd|blvd|hwy|mt)\.$',
                           re.IGNORECASE)
_FINISHED = re.compile(r'[.!?]["\'\u201d\u2019)\]]*$')


def _strip_lead(text: str) -> str:
    """Remove the labels and timestamps in front of a line or sentence."""
    stripped = text
    while True:
        shorter = _TIMESTAMP.sub('', _LABEL.sub('', stripped))
        if shorter == stripped:
            break
        stripped = shorter
    if stripped != text:
        stripped = stripped[:1].upper() + stripped[1:]
    return stripped


def _paragraph(text: str) -> str:
    # Invisible characters (zero-width spaces and the like) would split a listed word.
    text = ''.join(c for c in text if unicodedata.category(c) != 'Cf')
    lines = []
    for line in _LINK.sub(r'\1', text).splitlines():
        # A heading has no closing mark; one that does is a sentence in bold.
        if _HEADING.match(line) and not _FINISHED.search(_MARKS.sub('', line).strip()):
            continue
        line = _MARKS.sub('', _BULLET.sub('', line))
        lines.append(_strip_lead(line.strip()))
    return ' '.join(' '.join(lines).split())


def _sentences(paragraph: str) -> list[str]:
    pieces, start = [], 0
    for end in _END.finditer(paragraph):
        if _ABBREVIATION.search(paragraph, start, end.end()):
            continue
        pieces.append(paragraph[start:end.end()])
        start = end.end()
    pieces.append(paragraph[start:])
    sentences = (_strip_lead(piece.strip()) for piece in pieces)
    # A piece without a letter is list numbering or stray punctuation.
    return [s for s in sentences if any(c.isalpha() for c in s)]


def _is_plate_token(token: str) -> bool:
    token = re.sub(r'[^A-Za-z0-9]', '', token)
    return (5 <= len(token) <= 8 and any(c.isalpha() for c in token)
            and any(c.isdigit() for c in token))


def _broken_rule(sentence: str) -> str | None:
    # Match on a plain form: full-width letters, curly apostrophes and long dashes.
    plain = unicodedata.normalize('NFKC', sentence).replace('\u2019', "'")
    plain = re.sub(r'[\u2010-\u2015\u2212]', '-', plain)
    tokens = re.findall(r'[A-Za-z0-9]+', plain) + _SPLIT_PLATE.findall(plain)
    if any(_is_plate_token(token) for token in tokens):
        return 'plate'
    for pattern in _AGED_SCENERY:
        plain = pattern.sub(r'\1new', plain)
    return next((rule for rule, pattern in _RULES.items() if pattern.search(plain)), None)


def clean(text) -> tuple[str | None, list[dict]]:
    """Return (summary or None, dropped) for a model's raw text.

    The summary is the first one or two sentences that pass, or None when none
    does. dropped lists {'rule', 'sentence'} for the local log only: it holds the
    very text that must not be published.
    """
    if not isinstance(text, str):
        return None, []
    kept, dropped = [], []
    sentences = _sentences(_paragraph(text))
    for index, sentence in enumerate(sentences):
        rule = _broken_rule(sentence)
        if rule is None and sentence in kept:
            rule = 'repeat'
        if rule is None and index == len(sentences) - 1 and not _FINISHED.search(sentence):
            rule = 'unfinished'
        if rule is None:
            kept.append(sentence)
        else:
            dropped.append({'rule': rule, 'sentence': sentence})
    if len(kept) < MIN_SENTENCES:
        return None, dropped
    return ' '.join(kept[:MAX_SENTENCES]), dropped
