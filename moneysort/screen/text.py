"""Screen texts. The code is written in English; Italian is looked up here, whole sentence first, then patterns.

A sentence without a translation is shown in English: better than nothing on a machine that needs help.
"""
import re
from decimal import Decimal, InvalidOperation

IT = {
    # pages
    "Counting": "Conteggio", "Move": "Muovi", "Drop place": "Deposito", "Calibrate": "Calibra",
    "Exchange rates": "Cambi", "System": "Sistema", "Close": "Chiudi",
    # the next step
    "Start": "Avvia", "Pause": "Pausa", "Resume": "Riprendi", "Motors on": "Accendi motori", "Home": "Azzera",
    "Wait": "Attendi",
    # state, and the line under it
    "Ready": "Pronta", "Stopped": "Ferma", "Not homed": "Da azzerare", "Working": "Al lavoro", "Paused": "In pausa",
    "Pausing": "Pausa in arrivo", "Starting": "Avvio in corso", "Needs help": "Serve aiuto", "Moving": "In movimento",
    "Motors off": "Motori spenti", "Press Home": "Premi Azzera", "Press Start": "Premi Avvia",
    "Press Resume": "Premi Riprendi", "Waiting for you": "In attesa di te", "Finishing this coin": "Finisco questa moneta",
    "Connecting to the machine": "Mi collego alla macchina", "Count finished": "Conteggio finito",
    "Hold to move": "Tieni premuto per muovere", "Nozzle not calibrated": "Ugello da calibrare",
    "looking": "Cerco le monete", "centring": "Mi centro sulla moneta", "photo": "Fotografo",
    "picking": "Prendo la moneta", "identifying": "Riconosco la moneta", "dropping": "Porto al deposito",
    "homing": "Azzero il braccio", "moving": "Vado in posizione", "calibrating": "Guardo la moneta",
    # main page
    "Total in euro": "Totale in euro", "Partial total in euro": "Totale parziale in euro",
    "Coins counted": "Monete contate", "Not recognised": "Non riconosciute", "Not recognised coin": "Non riconosciuta",
    "More coins": "Altre monete", "More currencies": "Altre valute", "Back to the top": "Torna all'inizio",
    "Rates of {0}": "Cambi del {0}", "Old rates: {0}": "Cambi vecchi: {0}",
    "No rate for {0}": "Senza cambio: {0}",
    # the computer
    "No network": "Nessuna rete", "Name {0}": "Nome {0}", "User {0}": "Utente {0}", "on for {0}": "acceso da {0}",
    # move
    "Out": "Avanti", "In": "Indietro", "Left": "Sinistra", "Right": "Destra", "Up": "Su", "Down": "Giù",
    "Base": "Base", "Shoulder": "Spalla", "Elbow": "Gomito", "Nozzle": "Ugello",
    "Home the arm to use the arrows": "Azzera il braccio per usare le frecce",
    "Locked while the machine works": "Bloccato mentre la macchina lavora",
    "Motors off: press Motors on": "Motori spenti: premi Accendi motori",
    # drop place
    "The arm leaves all the coins here.": "Qui il braccio lascia tutte le monete.",
    "In Move, bring the nozzle above the container.": "In Muovi porta l'ugello sopra il contenitore.",
    "Come back here and press Save this place.": "Torna qui e premi Salva posizione.",
    "Place saved": "Posizione salvata", "Place not saved yet": "Posizione non ancora salvata",
    "Go to the drop place": "Vai al deposito", "Save this place": "Salva posizione",
    # calibrate
    "Put ONE coin 31 cm from the base, straight ahead.": "Metti UNA moneta a 31 cm dalla base, dritto davanti.",
    "Press Look at the coin.": "Premi Guarda la moneta.",
    "In Move, lower the nozzle onto the middle of the coin.": "In Muovi abbassa l'ugello sul centro della moneta.",
    "Come back here and press Save the touch.": "Torna qui e premi Salva il contatto.",
    "Look at the coin": "Guarda la moneta", "Save the touch": "Salva il contatto",
    "Nozzle calibrated": "Ugello calibrato", "Coin seen: go to step 3": "Moneta vista: vai al punto 3",
    # exchange rates
    "Currency": "Valuta", "Counted": "Contate", "In euro": "In euro", "no rate": "manca", "One euro is": "Un euro vale",
    "Download every day": "Scarica ogni giorno", "On": "Sì", "Off": "No", "Save": "Salva",
    "No foreign coins yet": "Ancora nessuna moneta straniera", "exchange rate saved": "Cambio salvato",
    "the rate must be a number": "Il cambio deve essere un numero",
    # system
    "Home the arm": "Azzera il braccio", "Go above the pile": "Vai sopra il mucchio", "Test the pump": "Prova la pompa",
    "New count": "Nuovo conteggio", "Restart": "Riavvia", "Power off": "Spegni", "Italiano": "English",
    "Arm": "Braccio", "Camera": "Fotocamera", "Pump": "Pompa", "Time": "Ora", "Last fault": "Ultimo guasto",
    "homed": "azzerato", "to be homed": "da azzerare", "motors off": "motori spenti", "calibrated": "calibrato",
    "to be calibrated": "da calibrare", "fitted": "montata", "not fitted": "non montata", "not ready": "non pronta",
    "Drop place not saved": "Deposito da salvare", "out of use": "fuori corso",
    "saved": "salvato", "not saved": "non salvato", "simulated": "simulata",
    # questions
    "Cancel": "Annulla", "Start a new count?": "Iniziare un nuovo conteggio?",
    "All counts go back to zero.": "Tutti i conteggi tornano a zero.",
    "Restart the machine?": "Riavviare la macchina?", "It takes about a minute.": "Ci vuole circa un minuto.",
    "Switch the machine off?": "Spegnere la macchina?",
    "To switch it on again, unplug it and plug it in.": "Per riaccenderla, stacca e riattacca la spina.",
    # what to do about a problem
    "Move the coin, then press Resume.": "Sposta la moneta, poi premi Riprendi.",
    "Check the internet, then press Resume.": "Controlla internet, poi premi Riprendi.",
    "Add credit to the account, then press Resume.": "Ricarica il credito, poi premi Riprendi.",
    "Save the right key, then press Resume.": "Salva la chiave giusta, poi premi Riprendi.",
    "Check the camera cable, then press Resume.": "Controlla il cavo della fotocamera, poi premi Riprendi.",
    "Check the machine, then press Resume.": "Controlla la macchina, poi premi Riprendi.",
    "Camera not ready": "Fotocamera non pronta", "Check the camera cable.": "Controlla il cavo della fotocamera.",
    # messages from the machine
    "done": "Finito: non vedo altre monete", "stopped": "Fermata", "paused": "In pausa",
    "done, but I still see something I cannot measure: check the table":
    "Finito, ma vedo ancora qualcosa che non riesco a misurare: controlla il tavolo",
    "no such currency": "Questa valuta non esiste", "stopped: motors off": "Fermata: motori spenti",
    "motors on: home the arm before using it": "Motori accesi: azzera il braccio prima di usarlo",
    "the arm is home": "Braccio azzerato", "drop place saved": "Posizione salvata",
    "teach the drop place first": "Prima salva il deposito",
    "too near the pile: the coins would be counted again":
    "Troppo vicino al mucchio: le monete sarebbero contate di nuovo",
    "calibration saved": "Calibrazione salvata",
    "coin seen: now move the nozzle until it touches the middle of the coin":
    "Moneta vista: ora porta l'ugello a toccare il centro della moneta",
    "look at the coin first": "Prima guarda la moneta", "no pump fitted": "Pompa non montata",
    "home the arm first": "Prima azzera il braccio",
    "already running": "La macchina sta già lavorando",
    "the motors are off: enable them first": "I motori sono spenti: accendili prima",
    "e-stopped: re-enable before moving": "I motori sono spenti: accendili prima",
    "home x & y before cartesian jog (need a position reference)": "Prima azzera il braccio",
    "busy: another move is running": "Il braccio si sta già muovendo",
    "calibrate the nozzle first": "Prima calibra l'ugello",
    "the coin is out of reach: move it 30 to 33 cm from the base": "Moneta fuori portata: mettila a 30-33 cm dalla base",
    "no recognition key: save it in secrets/deepseek.key":
    "Manca la chiave per il riconoscimento: salvala in secrets/deepseek.key",
    "the recognition key is not valid": "La chiave per il riconoscimento non è valida",
    "the recognition account has no credit left": "Il credito per il riconoscimento è finito",
    "recognition service busy": "Servizio di riconoscimento occupato",
    "recognition service sent an unreadable answer": "Risposta illeggibile dal servizio di riconoscimento",
    "the machine is busy: stop it first": "La macchina sta lavorando: prima fermala",
    "that cannot be right: the nozzle must touch the same coin the camera saw":
    "Non può essere giusto: l'ugello deve toccare la stessa moneta vista dalla fotocamera",
    "no picture from the camera": "Nessuna immagine dalla fotocamera",
    "the picture did not follow the arm": "L'immagine non segue il braccio",
    "lost sight of the coin": "Moneta persa di vista", "the coin was not picked up": "La moneta non è stata presa",
    "no clear edge around the coin": "Bordo della moneta poco chiaro", "no room to move": "Non c'è spazio per muoversi",
    "the control program stopped: starting it again": "Il programma di controllo si è fermato: lo riavvio",
}
PATTERNS = [
    (r"cannot pick this coin: (.*)", "{0}"),
    (r"error: (.*)", "Errore: {0}"),
    (r"camera not ready: (.*)", "Fotocamera non pronta: {0}"),
    (r"recognition service not reachable \((.*)\)", "Riconoscimento non raggiungibile ({0})"),
    (r"recognition service busy \((.*)\)", "Servizio di riconoscimento occupato ({0})"),
    (r"the recognition service rejected the request \((.*)\)", "Il servizio di riconoscimento ha rifiutato la richiesta ({0})"),
    (r"home switch (.*) does not read stably.*", "Finecorsa {0} instabile: controlla il cavo. Mi sono fermata."),
    (r"put exactly one coin under the camera \(I see (\d+)\)", "Metti una sola moneta sotto la fotocamera (ne vedo {0})"),
]
ADVICE = [      # what a person can do, for each problem that pauses the machine
    (r"not reachable|service busy|unreadable", "Check the internet, then press Resume."),
    (r"no credit", "Add credit to the account, then press Resume."),
    (r"recognition key", "Save the right key, then press Resume."),
    (r"no picture from the camera", "Check the camera cable, then press Resume."),
    (r"coin|did not follow the arm|no room", "Move the coin, then press Resume."),
    (r"", "Check the machine, then press Resume."),
]
MONTHS = {"it": "gen feb mar apr mag giu lug ago set ott nov dic".split(),
          "en": "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()}


def t(text, lang="it"):
    if lang != "it" or not text:
        return text
    if text in IT:
        return IT[text]
    for pattern, out in PATTERNS:
        m = re.fullmatch(pattern, text, re.S)
        if m:
            return out.format(*(t(g, lang) for g in m.groups()))
    return text


def advice(message):
    return next(todo for pattern, todo in ADVICE if re.search(pattern, message))


def number(value, lang="it", places=None):
    """1234.5 -> "1.234,50" in Italian, "1,234.50" in English. `places` = least number of decimals."""
    try:
        d = Decimal(str(value))
    except InvalidOperation:
        return str(value)
    if places is not None and -d.as_tuple().exponent < places:
        d = d.quantize(Decimal(1).scaleb(-places))
    out = format(d, ",f")
    return out.translate(str.maketrans(",.", ".,")) if lang == "it" else out


def coin(label, lang="it"):
    """"USD 0.25" -> "USD 0,25", "GBP 1 (out of use)" -> "GBP 1, fuori corso"."""
    currency, _, rest = label.partition(" ")
    amount, _, old = rest.partition(" ")
    return f"{currency} {number(amount, lang)}" + (", " + t("out of use", lang) if old else "") if amount else label


def date(iso, lang="it"):
    """"2026-12-30" -> "30 dic 2026"."""
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)", iso or "")
    return f"{int(m[3])} {MONTHS[lang][int(m[2]) - 1]} {m[1]}" if m else iso or ""
