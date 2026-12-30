"""Screen texts. The code is written in English; Italian is looked up here, whole sentence first, then patterns.

A sentence without a translation is shown in English: better than nothing on a machine that needs help.
"""
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

from moneysort.events import EVENTS, fill

IT = {
    # pages
    "Counting": "Conteggio", "Move": "Muovi", "Drop place": "Deposito", "Calibrate": "Calibra",
    "Exchange rates": "Cambi", "System": "Sistema", "Event log": "Registro", "Close": "Chiudi",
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
    # test a coin
    "Test a coin": "Prova moneta", "Put ONE coin in the middle of the picture.": "Metti UNA moneta al centro dell'immagine.",
    "Press Test. The arm stays still.": "Premi Prova. Il braccio resta fermo.",
    "Is the coin small in the picture? Press Go closer, then Test.":
    "La moneta si vede piccola? Premi Avvicina, poi Prova.",
    "the two answers differ": "Le due risposte sono diverse", "the answers are not sure": "Le risposte non sono sicure",
    "no coin in circulation has this value": "Non esiste una moneta di questo valore",
    "the diameter does not fit this coin": "Il diametro non è quello di questa moneta",
    "Answers": "Risposte", "does not know": "non lo so", "Photo not sharp": "Foto non nitida",
    "no large picture": "Manca la foto grande",
    "the edge is not clear": "Il bordo non è chiaro",
    "more than one coin there": "C'è più di una moneta",
    "another coin is there": "C'è un'altra moneta",
    "the coin is outside it": "La moneta è fuori",
    "the metal does not fit this coin": "Il metallo non è quello di questa moneta",
    "diameter not measured: raise the arm": "Diametro non misurato: alza il braccio", "Not counted": "Non contata",
    "copper": "rame", "yellow": "giallo", "silver": "argento", "bimetal": "due metalli",
    "bimetal, yellow centre": "centro giallo", "bimetal, silver centre": "centro argento",
    "Photo only": "Solo foto", "Tap: relief": "Tocca: rilievo", "Tap: photo": "Tocca: foto", "Sharpness": "Nitidezza", "Nozzle height": "Altezza ugello", "not known": "non nota",
    "Fine": "Fine", "Fast": "Veloce",
    "photo only: {px} px, sharpness {sharp}[, {mm} mm]": "solo foto: {px} px, nitidezza {sharp}[, {mm} mm]",
    "Test": "Prova", "Test again": "Riprova", "Go closer": "Avvicina", "Back": "Indietro", "Test the coin": "Prova moneta",
    "Go closer moves the arm!": "Avvicina muove il braccio!",
    "To go closer, home the arm first": "Per avvicinare, prima azzera il braccio",
    "Coin too dark": "Moneta troppo scura", "Coin too bright": "Moneta troppo chiara",
    "Certainty": "Sicurezza", "Diameter": "Diametro", "Distance": "Distanza", "Coin width": "Larghezza moneta",
    "not measured": "non misurato", "approaching": "Mi avvicino alla moneta",
    "I see no coin: put one in the middle of the picture": "Non vedo monete: mettine una al centro dell'immagine",
    "I cannot measure how far the coin is: raise the arm":
    "Non riesco a misurare la distanza della moneta: alza il braccio",
    "close to the coin: now press Test": "Sono vicina alla moneta: ora premi Prova",
    "the arm is moving: wait until it stands still": "Il braccio si muove: aspetta che si fermi",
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
    # event log: the page
    "All": "Tutti", "Warnings": "Avvisi", "Alarms": "Allarmi", "Confirm alarms": "Conferma allarmi",
    "Older": "Più vecchi", "New events": "Nuovi eventi", "Today": "Oggi", "No events": "Nessun evento",
    "Info": "Info", "Warning": "AVVISO", "Alarm": "ALLARME", "Confirmed": "Confermato", "Ended": "Rientrato",
    "Since {0}": "Da: {0}", "Since {0}, confirmed": "Da: {0}, confermato", "Ended, to be confirmed": "Rientrato, da confermare",
    "{0} more alarms": "Altri allarmi: {0}", "The log cannot be saved: disk full?": "Non riesco a salvare il registro: disco pieno?",
    "{0}, {1} more times": "{0}, altre {1} volte",
    # event log: the sentences of events.py
    "program started[, version {version}]": "programma avviato[, versione {version}]", "program closed": "programma chiuso",
    "the program was cut off last time[: last event {last}]":
    "l'ultima volta il programma si è interrotto[: ultimo evento {last}]",
    "the program could not start: {why}": "il programma non è partito: {why}",
    "the clock was changed by {seconds} s": "orologio cambiato di {seconds} s",
    "{lost} events not recorded: too many at once": "{lost} eventi non registrati: troppi insieme",
    "internal error: {why}": "errore interno: {why}",
    "no signal from the screen: count paused": "schermo bloccato: conteggio in pausa", "screen closed": "schermo chiuso",
    "the computer is too hot: {temp} °C": "computer troppo caldo: {temp} °C",
    "the computer's power supply is too weak": "alimentazione del computer troppo debole",
    "the computer's power supply was weak for a moment": "alimentazione del computer debole per un attimo",
    "the computer has slowed itself down": "il computer ha rallentato da solo",
    "the computer is back to full speed": "il computer è tornato alla velocità normale",
    "the disk is nearly full: {free} GB free": "disco quasi pieno: {free} GB liberi",
    "network lost": "rete persa", "network connected, IP {ip}": "rete collegata, IP {ip}",
    "STOP pressed": "premuto STOP", "pressed: {button}": "premuto: {button}",
    "{name}: {new}[, before {old}]": "{name}: {new}[, prima {old}]",
    "count cleared: there were {coins} coins and {unknown} not recognised":
    "conteggio azzerato: erano {coins} monete e {unknown} non riconosciute",
    "not done: {why}": "non eseguito: {why}",
    "homing started": "azzeramento iniziato", "homing finished in {seconds} s": "braccio azzerato in {seconds} s",
    "homing interrupted after {seconds} s": "azzeramento interrotto dopo {seconds} s",
    "homing failed: {why}": "azzeramento non riuscito: {why}",
    "move started": "movimento iniziato", "move finished in {seconds} s": "movimento finito in {seconds} s",
    "move interrupted after {seconds} s": "movimento interrotto dopo {seconds} s",
    "move failed: {why}": "movimento non riuscito: {why}",
    "calibration: looking for the coin": "calibrazione: cerco la moneta",
    "calibration: coin seen in {seconds} s": "calibrazione: moneta vista in {seconds} s",
    "calibration interrupted after {seconds} s": "calibrazione interrotta dopo {seconds} s",
    "calibration failed: {why}": "calibrazione non riuscita: {why}",
    "going closer to the coin": "mi avvicino alla moneta", "close to the coin after {seconds} s": "vicino alla moneta in {seconds} s",
    "going closer interrupted after {seconds} s": "avvicinamento interrotto dopo {seconds} s",
    "could not go closer: {why}": "avvicinamento non riuscito: {why}",
    "coin test started": "prova moneta iniziata", "coin test finished in {seconds} s": "prova moneta finita in {seconds} s",
    "coin test interrupted after {seconds} s": "prova moneta interrotta dopo {seconds} s",
    "coin test failed: {why}": "prova moneta non riuscita: {why}",
    "coin test: {currency} {value}, {confidence}% sure, {px} px[, {mm} mm][, {cents} US cents]":
    "prova moneta: {currency} {value}, sicura al {confidence}%, {px} px[, {mm} mm][, {cents} cent. USD]",
    "coin test: not recognised[, {why}], {px} px[, {mm} mm][, {cents} US cents]":
    "prova moneta: non riconosciuta[, {why}], {px} px[, {mm} mm][, {cents} cent. USD]",
    "coin test: no answer, {px} px[, {mm} mm], {why}": "prova moneta: nessuna risposta, {px} px[, {mm} mm], {why}",
    "hand move started: {way}": "movimento a mano iniziato: {way}",
    "hand move ended after {seconds} s: {way}": "movimento a mano finito dopo {seconds} s: {way}",
    "end of travel reached: {joint}": "fine corsa raggiunto: {joint}",
    "the motor commands are stuck": "comandi dei motori bloccati", "arm error: {why}": "errore del braccio: {why}",
    "home switch pressed: {joint}": "finecorsa premuto: {joint}",
    "home switch released: {joint}": "finecorsa rilasciato: {joint}",
    "home switch unstable: {joint}, {changes} changes in {seconds} s":
    "finecorsa instabile: {joint}, {changes} scatti in {seconds} s",
    "camera connected[: {mode}]": "fotocamera collegata[: {mode}]", "camera mode: {mode}": "modo della fotocamera: {mode}",
    "camera not connected": "fotocamera scollegata",
    "count started": "conteggio iniziato", "count paused": "conteggio in pausa", "count resumed": "conteggio ripreso",
    "count finished: {coins} coins in {seconds} s": "conteggio finito: {coins} monete in {seconds} s",
    "count interrupted after {coins} coins": "conteggio interrotto dopo {coins} monete",
    "the count ended with an error: {why}": "conteggio finito con un errore: {why}", "{why}": "{why}",
    "coin {coin}: seen": "moneta {coin}: vista", "coin {coin}: picked up": "moneta {coin}: presa",
    "coin {coin}: {why}": "moneta {coin}: {why}",
    "coin {coin}: put back, maybe two together": "moneta {coin}: rimessa giù, forse erano due",
    "coin {coin}: put down[, {what}]": "moneta {coin}: depositata[, {what}]",
    "coin {coin}: counted[, {what}]": "moneta {coin}: contata[, {what}]",
    "coin {coin}: {currency} {value}, {confidence}% sure, {seconds} s[, {cents} US cents]":
    "moneta {coin}: {currency} {value}, sicura al {confidence}%, {seconds} s[, {cents} cent. USD]",
    "coin {coin}: not recognised[, {why}], {seconds} s[, {cents} US cents]":
    "moneta {coin}: non riconosciuta[, {why}], {seconds} s[, {cents} cent. USD]",
    "coin {coin}: attempt {attempt}, {why}": "moneta {coin}: tentativo {attempt}, {why}",
    "{number} exchange rates from {site}": "{number} cambi scaricati da: {site}",
    "no exchange rates from {site}": "nessun cambio da: {site}",
    "exchange rate {currency}: {new}[, before {old}]": "cambio {currency}: {new}[, prima {old}]",
    "pump on": "pompa accesa", "pump off": "pompa spenta",
    # event log: names inside the sentences
    "elbow": "gomito", "shoulder": "spalla", "base": "base", "not recognised": "non riconosciuta",
    "European Central Bank": "Banca Centrale Europea", "Bank of Italy": "Banca d'Italia",
    "Speed of the moves": "velocità dei movimenti", "Nozzle and camera": "distanza tra ugello e fotocamera",
    "Camera height": "altezza della fotocamera", "Place for coins not recognised": "deposito delle non riconosciute",
    "Daily rate download": "download dei cambi", "Language": "lingua", "Italian": "italiano", "English": "inglese",
}
NAMES = {   # how the log calls what the program calls so
    "ecb": "European Central Bank", "italy": "Bank of Italy", "pps": "Speed of the moves", "tool_offset_mm": "Nozzle and camera",
    "touch_margin_mm": "Camera height", "drop_mm": "Drop place", "reject_mm": "Place for coins not recognised",
    "rates_download": "Daily rate download", "language": "Language", "it": "Italian", "en": "English",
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
IT.update({     # the camera page and its lines in the log
    "Exposure": "Esposizione", "Gain": "Guadagno", "White balance": "Bilanciamento del bianco", "Contrast": "Contrasto",
    "Brightness": "Luminosità", "Saturation": "Saturazione", "Gamma": "Gamma", "Backlight compensation": "Controluce",
    "Mains frequency": "Frequenza di rete", "Exposure mode": "Modo esposizione", "White balance mode": "Modo del bianco",
    "Exposure (ms)": "esposizione (ms)", "gain": "guadagno", "white balance (K)": "bianco (K)", "sharpness": "nitidezza",
    "contrast": "contrasto", "brightness": "luminosità", "saturation": "saturazione", "gamma": "gamma",
    "backlight compensation": "controluce", "mains frequency": "frequenza di rete", "exposure mode": "modo esposizione",
    "white balance mode": "modo del bianco", "automatic": "automatico", "manual": "manuale", "off": "spenta",
    "Automatic": "Auto", "Auto": "Auto", "Manual": "Manuale", "By itself": "Automatico",
    "Main": "Principali", "Other": "Altre", "Copy from automatic": "Copia dall'automatico", "Defaults": "Predefinite",
    "No": "No", "Yes": "Sì", "Off": "No", "Mains": "Rete",
    "Changes show in the picture at once.": "Le modifiche si vedono subito nell'immagine.",
    "The camera refused: {0}. The earlier value stays.": "La fotocamera rifiuta: {0}. Resta il valore di prima.",
    "Long exposure: the picture is slower.": "Esposizione lunga: l'immagine va più lenta.",
    "To change the gain, set the exposure to Manual.": "Per il guadagno, metti l'esposizione su Manuale.",
    "Restore the camera settings?": "Rimettere le impostazioni della fotocamera?",
    "All camera settings go back to how they were at first.": "La fotocamera torna tutta come all'inizio.",
    "Restore": "Rimetti", "the camera does not offer these settings": "La fotocamera non offre queste regolazioni",
    "the automatic picture could not be matched: check the picture":
    "Immagine automatica non raggiunta: controlla l'immagine",
    "Matching the automatic picture: a few seconds.": "Cerco la stessa immagine: qualche secondo.",
    "camera, {name}: {new}[, before {old}]": "fotocamera, {name}: {new}[, prima {old}]",
    "camera: automatic values copied[, exposure {ms} ms][, gain {gain}][, white balance {kelvin} K]":
    "fotocamera: copiati i valori automatici[, esposizione {ms} ms][, guadagno {gain}][, bianco {kelvin} K]",
    "camera: default settings restored": "fotocamera: impostazioni predefinite",
    "the camera refused a value: {name}": "la fotocamera ha rifiutato un valore: {name}",
})
NAMES.update({
    "cam_auto_exposure": "exposure mode", "cam_auto_white_balance": "white balance mode", "cam_exposure": "Exposure (ms)",
    "cam_gain": "gain", "cam_white_balance": "white balance (K)", "cam_sharpness": "sharpness",
    "cam_contrast": "contrast", "cam_brightness": "brightness", "cam_saturation": "saturation", "cam_gamma": "gamma",
    "cam_backlight_compensation": "backlight compensation", "cam_power_line_frequency": "mains frequency",
    "cam_auto": "automatic", "cam_manual": "manual", "cam_off": "off",
})
IT.update({     # teaching coins (teach.py, teach_page.py), and answers from the samples
    "Teach a coin": "Impara moneta", "Which currency?": "Quale valuta?", "{0}: which value?": "{0}: quale valore?",
    "Which code? {0}": "Quale sigla? {0}", "Another": "Altra", "Token": "Gettone",
    "Learnt coins ({0})": "Monete imparate ({0})", "Learnt coins": "Monete imparate",
    "DeepSeek: on": "DeepSeek: sì", "DeepSeek: off": "DeepSeek: no", "Next": "Avanti", "Still valid: no": "Valida: no",
    "Still valid: yes": "Valida: sì", "Side 1": "Lato 1", "Side 2": "Lato 2", "Take the photo": "Scatta",
    "Undo last photo": "Annulla ultima", "Other coin": "Cambia moneta", "Keep it anyway": "Tieni lo stesso",
    "Throw it away": "Scarta", "Photos of this side: {0} of {1}": "Foto di questo lato: {0} di {1}",
    "Photos of this side: {0}": "Foto di questo lato: {0}", "Turn the coin by a sixth.": "Gira la moneta di un sesto.",
    "This side is done.": "Questo lato è fatto.", "Now turn it over and choose side 2.": "Ora voltala e scegli il lato 2.",
    "Photo not kept:": "Foto non tenuta:", "Careful:": "Attenzione:",
    "the coin is cut off: put it in the middle": "la moneta è tagliata: mettila al centro",
    "no readable picture": "Immagine illeggibile",
    "the photo is not sharp": "la foto non è nitida",
    "the coin was hardly turned since an earlier photo": "la moneta è girata troppo poco",
    "already learnt as {0}": "la conosco già come {0}", "Side {0}: {1}": "Lato {0}: {1}",
    "More photos": "Altre foto", "Delete": "Cancella", "No coin learnt yet": "Nessuna moneta imparata",
    "One moment": "Un momento", "More letters": "Altre lettere",
    "Delete the photos of this coin?": "Cancellare le foto di questa moneta?", "{0}: {1} photos": "{0}: {1} foto",
    "that is not a coin": "Questa non è una moneta", "there is no photo to undo": "Non c'è una foto da annullare",
    "not a coin": "non è una moneta", "Not a coin": "Non è una moneta", "token {0}": "gettone {0}",
    "not among the samples": "non è tra i campioni", "Known from the samples": "Riconosciuta dai campioni",
    "Samples only": "Solo campioni", "Score": "Punteggio", "Ask DeepSeek": "chiedi a DeepSeek",
    "learning photo started": "foto da imparare iniziata",
    "learning photo finished in {seconds} s": "foto da imparare finita in {seconds} s",
    "learning photo interrupted after {seconds} s": "foto da imparare interrotta dopo {seconds} s",
    "learning photo failed: {why}": "foto da imparare non riuscita: {why}",
    "learnt: {what}, side {side}, photo {number}": "imparata: {what}, lato {side}, foto {number}",
    "learnt photos removed: {number} of {what}": "foto imparate cancellate: {number} di {what}",
    "coin {coin}: {currency} {value} from the samples, score {score}, {seconds} s":
    "moneta {coin}: {currency} {value} dai campioni, punteggio {score}, {seconds} s",
    "coin {coin}: not a coin, {what}, score {score}, {seconds} s":
    "moneta {coin}: non è una moneta, {what}, punteggio {score}, {seconds} s",
    "coin test: {currency} {value} from the samples, score {score}, {px} px[, {mm} mm]":
    "prova moneta: {currency} {value} dai campioni, punteggio {score}, {px} px[, {mm} mm]",
    "coin test: not a coin, {what}, score {score}, {px} px[, {mm} mm]":
    "prova moneta: non è una moneta, {what}, punteggio {score}, {px} px[, {mm} mm]",
})
NAMES["ask_online"] = "Ask DeepSeek"
PATTERNS.append((r"token (\d+)", "gettone {0}"))
PATTERNS.append((r"the camera does not accept this value: (.*)", "La fotocamera non accetta questo valore: {0}"))
ADVICE = [      # what a person can do, for each problem that pauses the machine
    (r"not reachable|service busy|unreadable", "Check the internet, then press Resume."),
    (r"no credit", "Add credit to the account, then press Resume."),
    (r"recognition key", "Save the right key, then press Resume."),
    (r"no picture from the camera", "Check the camera cable, then press Resume."),
    (r"coin|did not follow the arm|no room", "Move the coin, then press Resume."),
    (r"", "Check the machine, then press Resume."),
]
COIN_WORDS = {  # one, more, one hundredth, more hundredths
    "EUR": {"it": ("euro", "euro", "centesimo di euro", "centesimi di euro"), "en": ("euro", "euros", "euro cent", "euro cents")},
    "USD": {"it": ("dollaro", "dollari", "centesimo di dollaro", "centesimi di dollaro"),
            "en": ("US dollar", "US dollars", "US cent", "US cents")},
    "GBP": {"it": ("sterlina", "sterline", "penny", "penny"), "en": ("pound", "pounds", "penny", "pence")},
    "CHF": {"it": ("franco svizzero", "franchi svizzeri", "centesimo di franco", "centesimi di franco"),
            "en": ("Swiss franc", "Swiss francs", "Swiss centime", "Swiss centimes")},
    "RUB": {"it": ("rublo", "rubli", "copeco", "copechi"), "en": ("rouble", "roubles", "kopeck", "kopecks")},
    "JPY": {"it": ("yen", "yen", "", ""), "en": ("yen", "yen", "", "")},
    "CNY": {"it": ("yuan", "yuan", "", ""), "en": ("yuan", "yuan", "", "")},
}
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
    """"USD 0.25" -> "USD 0,25", "GBP 1 (out of use)" -> "GBP 1, fuori corso"; a token's name stays."""
    if not re.match(r"[A-Z]{3} ", label):
        return t(label, lang)
    currency, _, rest = label.partition(" ")
    amount, _, old = rest.partition(" ")
    return f"{currency} {number(amount, lang)}" + (", " + t("out of use", lang) if old else "") if amount else label


def coin_words(label, lang="it"):
    """"EUR 0.05" -> "5 centesimi di euro", "USD 2" -> "2 dollari"; a currency without words as in `coin`."""
    currency, _, rest = label.partition(" ")
    amount, _, old = rest.partition(" ")
    if currency not in COIN_WORDS:
        return coin(label, lang)
    one, many, cent, cents = COIN_WORDS[currency][lang]
    n = Decimal(amount)
    if n < 1 and cent and n * 100 == int(n * 100):
        n, one, many = n * 100, cent, cents
    return f"{number(format(n.normalize(), 'f'), lang)} {one if n == 1 else many}" + (", " + t("out of use", lang) if old else "")


def date(iso, lang="it"):
    """"2026-12-30" -> "30 dic 2026"."""
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)", iso or "")
    return f"{int(m[3])} {MONTHS[lang][int(m[2]) - 1]} {m[1]}" if m else iso or ""


def moment(iso, lang="it"):
    """"2026-12-30T14:31:07..." -> "30 dic 14:31"."""
    d = datetime.fromisoformat(iso)
    return f"{d.day} {MONTHS[lang][d.month - 1]} {d:%H:%M}"


def _value(name, v, lang):
    if isinstance(v, bool):
        return t("On" if v else "Off", lang)
    if isinstance(v, (int, float)):
        return number(f"{v:.2g}" if name == "cents" else int(v) if v == int(v) else v, lang)
    if isinstance(v, list):
        return ("; " if v and not isinstance(v[0], str) else ", ").join(_value(name, x, lang) for x in v)
    v = str(v or "")
    if name == "last" and v:
        return moment(v, lang)
    if name == "what" and v != "not recognised":
        return coin(v, lang)
    if name in ("value", "old", "new") and v not in NAMES:
        return number(v, lang)
    out = t(NAMES.get(v, v), lang)
    return out[0].lower() + out[1:] if name == "why" and out[1:2].islower() else out     # inside a sentence


def event(e, lang="it"):
    """The sentence of an event of the log (events.py) for the screen."""
    v = e.get("v")
    out = e["text"]
    if e["code"] in EVENTS and isinstance(v, dict):
        out = fill(t(EVENTS[e["code"]][2], lang), {k: _value(k, x, lang) for k, x in v.items()})
    if e.get("times"):
        out = t("{0}, {1} more times", lang).format(out, number(e["times"], lang))
    out = re.sub(r"(\d) (?=(?:s|GB|°C|volte|cent\.)(?:\W|$))", "\\1\u00a0", out)       # a number stays with its unit
    return out[:1].upper() + out[1:]
