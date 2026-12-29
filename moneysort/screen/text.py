"""Screen texts. The code is written in English; Italian is looked up here, whole sentence first, then patterns.

A sentence without a translation is shown in English: better than nothing on a machine that needs help.
"""
import re

IT = {
    "SERVICE": "SERVIZIO", "BACK": "CHIUDI", "START": "AVVIA", "COUNT": "CONTA", "PAUSE": "PAUSA", "RESUME": "RIPRENDI",
    "MOTORS ON": "ACCENDI MOTORI", "HOME": "AZZERA", "Move": "Muovi", "Bins": "Vaschette",
    "Calibrate": "Calibra", "System": "Sistema",
    # status line
    "READY": "PRONTA", "STOPPED": "FERMA", "NOT HOMED": "DA AZZERARE", "WORKING": "AL LAVORO", "PAUSED": "IN PAUSA",
    "PAUSING": "PAUSA IN ARRIVO", "STARTING": "AVVIO IN CORSO", "NEEDS HELP": "SERVE AIUTO", "MOVING": "IN MOVIMENTO",
    "looking": "cerco le monete", "centring": "mi centro sulla moneta", "photo": "fotografo", "picking": "prendo la moneta",
    "identifying": "riconosco la moneta", "dropping": "porto nella vaschetta",
    # main page
    "Bin": "Vasch.", "Coin": "Moneta", "Count": "Pezzi", "Rejected": "Scartate", "TOTAL": "TOTALE",
    "No coins yet": "Ancora nessuna moneta", "camera not ready": "fotocamera non pronta",
    # service page
    "Out": "Avanti", "In": "Indietro", "Left": "Sinistra", "Right": "Destra", "Up": "Su", "Down": "Giù",
    "Shoulder": "Spalla", "Elbow": "Gomito", "Hold a button to move. The arm stops when you let go.":
    "Tieni premuto per muovere. Il braccio si ferma quando lasci.",
    "Home the arm to use the arrows": "Azzera il braccio per usare le direzioni",
    "Go there": "Vai lì", "Save this position": "Salva posizione", "empty": "vuota", "Reject": "Scarto",
    "1. Put ONE coin 31 cm from the base, straight ahead.\n2. Press Look at the coin.\n"
    "3. In Move, bring the nozzle down until it touches the middle of the coin.\n4. Come back here and press Save the touch.":
    "1. Metti UNA moneta a 31 cm dalla base, dritto davanti.\n2. Premi Guarda la moneta.\n"
    "3. In Muovi, abbassa l'ugello fino a toccare il centro della moneta.\n4. Torna qui e premi Salva il contatto.",
    "Look at the coin": "Guarda la moneta", "Save the touch": "Salva il contatto",
    "Nozzle calibrated": "Ugello calibrato", "Nozzle not calibrated": "Ugello non calibrato",
    "Home the arm": "Azzera il braccio", "Go to the looking place": "Vai alla ricerca", "Test the pump": "Prova la pompa",
    "Count only": "Solo conteggio", "New count": "Nuovo conteggio", "Restart": "Riavvia", "Power off": "Spegni",
    "Italiano": "English", "Camera": "Fotocamera", "Nozzle at": "Ugello a", "not ready": "non pronta", "Yes": "Sì",
    "Set all counts to zero? Do this when the bins are empty.":
    "Azzerare tutti i conteggi? Fallo quando le vaschette sono vuote.",
    "Restart the machine?": "Riavviare la macchina?", "Switch the machine off?": "Spegnere la macchina?",
    # messages from the machine
    "done": "finito: non vedo altre monete", "stopped": "fermata", "paused": "in pausa",
    "stopped: motors off": "Fermata: motori spenti",
    "motors on: home the arm before using it": "Motori accesi: azzera il braccio prima di usarlo",
    "the arm is home": "Braccio azzerato", "bin position saved": "Posizione salvata",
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
    "no pump fitted: use count only": "Pompa non montata: usa Solo conteggio",
    "calibrate the nozzle first": "Prima calibra l'ugello",
    "the coin is out of reach: move it 30 to 33 cm from the base": "moneta fuori portata: mettila a 30-33 cm dalla base",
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
    "the picture did not follow the arm": "l'immagine non segue il braccio",
    "lost sight of the coin": "moneta persa di vista", "the coin was not picked up": "la moneta non è stata presa",
    "no clear edge around the coin": "bordo della moneta poco chiaro", "no room to move": "non c'è spazio per muoversi",
    "the control program stopped: starting it again": "Il programma di controllo si è fermato: lo riavvio",
}
PATTERNS = [
    (r"cannot pick this coin: (.*)", "Non riesco a prendere questa moneta: {0}"),
    (r"error: (.*)", "Errore: {0}"),
    (r"camera not ready: (.*)", "Fotocamera non pronta: {0}"),
    (r"recognition service not reachable \((.*)\)", "Riconoscimento non raggiungibile: controlla internet ({0})"),
    (r"recognition service busy \((.*)\)", "Servizio di riconoscimento occupato ({0})"),
    (r"the recognition service rejected the request \((.*)\)", "Il servizio di riconoscimento ha rifiutato la richiesta ({0})"),
    (r"home switch (.*) does not read stably.*", "Finecorsa {0} instabile: controlla il cavo. Mi sono fermata."),
    (r"put exactly one coin under the camera \(I see (\d+)\)", "Metti una sola moneta sotto la fotocamera (ne vedo {0})"),
]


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
