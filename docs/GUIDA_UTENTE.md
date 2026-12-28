# Guida all’installazione e all’uso

## Prima di iniziare

Servono Home Assistant Core **2026.10.4 o successivo**, HACS e un account
**MELCloud Home** con la pompa già visibile nell’app Mitsubishi.
La 1.0.0-rc.4 è una prerelease, visibile in HACS solo con le versioni beta
attive. Per provare uno ZIP su una copia isolata segui la
[procedura con backup e ripristino](AGGIORNAMENTI.md).
Le prove locali coprono i Core 2026.10.4 e 2026.12.3.
[Requisiti completi, browser, account e matrice FTC](REQUISITI_E_COMPATIBILITA.md).

Non servono Asgard, accesso al quadro elettrico o modifiche ai collegamenti.
Se sai già aprire HACS, puoi seguire questi passaggi. L’installazione di HACS
stesso non è compresa: consulta la [sua guida ufficiale](https://www.hacs.xyz/docs/use/).

### Cosa viene installato automaticamente

Home Assistant gestisce la libreria Python `aiomelcloudhome` nella versione
richiesta dall’integrazione ufficiale `melcloud_home`. Carica anche il componente
`zeroconf` per la ricerca locale. Non devi installare pacchetti Python a mano.
Occorrono Internet e un ambiente HA che consenta l’installazione delle
dipendenze; un errore di rete o permessi può impedirne lo scaricamento.

La plancia usa solo schede e icone native di HA: non richiede Mushroom,
card-mod o altri plugin. HACS va invece installato separatamente una volta.
Non vengono installati automaticamente hardware, applicazioni Mitsubishi,
ESPHome su schede fisiche o aggiornamenti del sistema operativo.

Se una dipendenza non viene installata, controlla i log di HA e la connessione
Internet; non modificare le impostazioni della pompa per risolvere il problema.

## 1. Scarica l’integrazione da GitHub con HACS

1. In Home Assistant apri **HACS**.
2. Apri il menu **⋮ → Repository personalizzate**.
3. Incolla `https://github.com/ThatsNotFullAuto/MelCloudHA`.
4. Scegli il tipo **Integrazione** e aggiungila.
5. Cerca **MELCloud Diagnostics**: l’icona è una casa azzurra con tre diamanti rossi.
6. Aprila e scarica la versione pubblicata.
7. Se HA chiede il riavvio, eseguilo quando è comodo.

Scaricare i file e configurare l’account sono due passaggi distinti.
Non rimuovere l’eventuale integrazione Mitsubishi già funzionante.

## 2. Avvia il wizard

Apri **Impostazioni → Dispositivi e servizi → Aggiungi integrazione** e cerca
**MELCloud Diagnostics**. La schermata di benvenuto spiega cosa verrà cercato.
Premi **Invia** per iniziare.

Il wizard non cambia temperature, modalità o impostazioni della pompa.

## 3. Leggi i risultati della ricerca

Il wizard controlla gli account della componente ufficiale **MELCloud Home**
già configurati in questa istanza HA. Se ne trova uno, puoi riutilizzarlo
senza riscrivere la password. L’indirizzo viene mostrato parzialmente mascherato.
Il riuso avviene soltanto dopo la tua scelta.

Cerca anche annunci ESPHome in rete e consulta i dispositivi già registrati
in HA. I risultati indicano l’origine: **registrato in HA** oppure
**rilevato in rete, da verificare**. I nomi sono indizi, non identificazioni certe.
Non viene avviata una scansione delle porte o tentato un accesso ai dispositivi.

La MAC-597IF-E può non comparire e ciò **non impedisce** il monitoraggio cloud.
Il wizard non può recuperare account o password dalla rete.

## 4. Accedi, se necessario

Scegli un account già trovato oppure **Accedi con un altro account**.
Usa le stesse credenziali dell’app **MELCloud Home**: non quelle del Wi-Fi,
di Home Assistant o del vecchio servizio MELCloud.

Se non ricordi la password, recuperala nell’app Mitsubishi e torna qui.
Le credenziali si inseriscono soltanto nella UI HA, non nella chat o su GitHub.
HA le conserva nella propria configurazione: proteggi accesso e backup.

## 5. Scegli la pompa

Dopo l’accesso compaiono le pompe aria-acqua associate al tuo account.
Seleziona quelle da monitorare, confrontandone i nomi con l’app Mitsubishi.
La prima versione non include gli impianti condivisi come ospite.

Il riepilogo finale elenca la selezione e conferma che partirai in **sola lettura**.
Conferma per completare l’aggiunta.

## 6. Controlla le prime letture

Apri il dispositivo appena aggiunto. Attendi il primo aggiornamento e confronta
qualche dato con MELCloud Home: temperatura acqua sanitaria, stato operativo,
metodo di regolazione e codice errore, se presente.

Un valore **sconosciuto** o **non disponibile** può dipendere dal cloud o da un
sensore non esposto; non indica automaticamente un guasto. Le letture possono
arrivare in ritardo. Lo storico errori viene interrogato ogni 15 minuti.

Se un valore non coincide, conserva il report: menu dell’integrazione →
**Scarica diagnostica**. Le letture disponibili sono sufficienti per iniziare;
non occorre abilitare le modifiche.

## La plancia Ecodan

### Aggiungere una singola vista

1. Apri **MELCloud Diagnostics → Configura → Aggiungi una vista**.
2. Seleziona l’unità e una vista. Copia lo YAML generato per quella sola vista.
3. Nella plancia di destinazione apri la modalità di modifica, crea una vista
   vuota e usa il suo editor YAML. Incolla e salva. Evita l’editor della
   configurazione grezza dell’intera plancia. Se il percorso è già utilizzato,
   cambia il campo `path` nella nuova vista.

| Vista | Come leggerla |
|---|---|
| Panoramica | Stato operativo, errori, connessione e ora dell’ultima acquisizione riuscita |
| Efficienza | COP, kWh, coperture, residui e costo. I dati di oggi sono provvisori. |
| Cronologia | Minuti osservati per ora, attività miste, lacune e temperature con orari indipendenti |
| Assistenza | Guasti, motivi delle segnalazioni e stato del Collaudo quando riguarda questa pompa |

Le quattro viste usano schede native di sola lettura. I dati della sessione
sono visibili quando il sensore `test_for_unit` corrisponde alla pompa. Se
mancano i sensori per un’intera sezione, il generatore la omette. Ripeti la
generazione se abiliti nuovi sensori o modifichi gli ID nel registro.

### COP con un intervallo

Alcune pompe inviano al cloud la potenza in kW interi, senza decimali. Sotto
1 kW il consumo può quindi risultare zero anche con la macchina in funzione.
Quando riconosce questi valori, il componente mostra accanto al COP i limiti
dovuti al troncamento, per esempio **3,20 · tra 1,78 e 4,00**. I limiti non
comprendono gli altri errori della stima Mitsubishi. Per un consumo affidabile
serve un contatore elettrico dedicato alla pompa.

### Interpretare un COP basso

Controlla prima la stessa pompa, la data locale, il momento dell’ultimo report
e la copertura. Verifica su una giornata conclusa se i kWh sono misurati,
stimati o di natura non dichiarata. Con 31,38 kWh termici e 19,08 elettrici
il rapporto è 1,644654… e la vista mostra 1,64. Due valori già arrotondati
non permettono di ricostruire sempre il rapporto originale.

Confronta riscaldamento e ACS separatamente quando ci sono ore attribuibili.
Le ore miste rimangono nel residuo. Evita di confrontare direttamente un COP
giornaliero complessivo con una prestazione nominale a temperatura fissa.
Guarda temperature esterne, mandata e attività su giorni simili. Un calo
ripetuto è un’indicazione da controllare. Senza segnali diretti non si
deducono avvii del compressore, sbrinamenti o interventi delle resistenze.

In **Periodo e tariffe** puoi definire date e prezzi facoltativi. In
**Recupera lo storico energia** la richiesta riguarda fino a sette giorni
precedenti. Se il prezzo manca, i kWh restano visibili. **Soglie e avvisi**
regola le segnalazioni locali. Per condividere soltanto aggregati scegli
**Riepilogo statistico**, seleziona le regole e autorizza la generazione
del JSON. Il download del Collaudo resta separato.

Consulta le [entità e i relativi attributi](ENTITA.md) e il
[contratto delle fonti locali](FONTI_LOCALI.md).

### Diagnostica nativa del dispositivo

Apri **Impostazioni → Dispositivi e servizi → Dispositivi**, seleziona il
dispositivo Ecodan interessato e scegli **⋮ → Scarica diagnostica**. Home
Assistant prepara il rapporto nativo del singolo dispositivo. È separato dal
rapporto dell’integrazione scaricato dal menu dell’account MELCloud Diagnostics
e dal rapporto del Collaudo.

Il contesto usa dati già acquisiti. Quando i dati sono validi e non è attivo un
Collaudo, la preparazione può fare una sola richiesta di lettura monitor ATW
con la sessione esistente. Non avvia polling periodico né invia comandi. Può
includere un inventario anonimo delle serie acqua ed energia già ricevute, senza
richiedere nuovi report.

Il monitor richiede un’unità connessa e dati acquisiti negli ultimi 180 secondi.
Dopo un tentativo attende almeno 60 secondi prima di accettarne un altro.
Se il monitor è indisponibile, i campi del contesto restano consultabili.
La sola potenza nominale non dimostra l’intervento di una resistenza.
La temperatura di mandata non permette di conoscere i litri al minuto.
[Come leggere i campi candidati](ENTITA.md#diagnostica-nativa-di-un-dispositivo).
I vecchi Collaudi non conservano la corrispondenza tra nomi oscurati e alias.
Restano invariati, senza migrazioni o nuove entità.

### Preparare la plancia completa

1. Apri **Configura** di MELCloud Diagnostics.
2. Scegli **Prepara la plancia Ecodan**.
3. Copia l’intero testo di configurazione mostrato: contiene già i nomi
   corretti dei tuoi sensori. Non modificare i nomi a mano.
4. Crea una **nuova plancia vuota** da **Impostazioni → Plance** e aprila.
5. Apri **Modifica plancia → ⋮ → Editor di configurazione grezza**.
6. Incolla il testo al posto del contenuto della nuova plancia e salva.

La preparazione non installa automaticamente la plancia. Usa una plancia
nuova per non sostituire una configurazione che utilizzi già. I nomi dei menu
possono variare leggermente con lingua e versione del frontend HA.

La plancia segue il tema chiaro/scuro di HA ed è suddivisa in stato generale,
acqua sanitaria, zone, grafico di 24 ore, guasti e collegamento. Una vista per
ciascuna pompa. Il grafico si popola con le letture future e richiede che il
Recorder di HA registri questi sensori.

Le icone aprono i dettagli: **non inviano comandi**. Le impostazioni di zona
possono riferirsi all’acqua: leggerle sempre insieme al metodo di regolazione.
La plancia non ricava le temperature di tutti i termostati delle camere.

Puoi poi personalizzare le schede con l’editor visivo HA. Gli aggiornamenti
dell’integrazione non sovrascrivono le modifiche alla tua plancia.
Se rinomini manualmente un’entità e una scheda perde il riferimento, rigenera
la configurazione e adatta la scheda interessata.

## Cambiare una temperatura, solo se desiderato

Questa funzione è separata dal monitoraggio e disabilitata inizialmente.

1. **Configura → Permessi di controllo**: abilita le modifiche manuali.
2. Torna in **Configura → Proponi modifica setpoint**.
3. Scegli la pompa e una temperatura con nome comprensibile.
4. Controlla valore attuale e limiti; inserisci il nuovo valore.
5. Prima conferma: rileggi il riepilogo e seleziona la casella per continuare.
6. Seconda conferma: autorizza l’invio della precisa modifica mostrata.
7. Leggi l’esito. Se non è verificato, controlla app/display prima di riprovare.

Entrambe le caselle partono deselezionate. La procedura scade dopo due minuti
dalla creazione della proposta. Se cambi idea, chiudi il wizard o prosegui
senza spuntare la conferma. Nessun invio avviene fino alla seconda conferma.

Se la zona usa la temperatura dell’acqua in mandata, la modifica ambiente
viene rifiutata: **non cambiare la regolazione dell’impianto per sbloccarla**.
Questa prima versione permette solo ACS e setpoint ambiente nelle condizioni
supportate. Non offre reset o configurazioni tecniche.

## Se qualcosa non funziona

Per chiedere aiuto, apri **Configura → Assistenza · prepara diagnostica**,
scegli il problema e segui le istruzioni. Dopo aver chiuso la procedura,
usa **Scarica diagnostica** nel menu dell’account dell’integrazione.
Conserva il file JSON senza modificarlo e allegalo alla richiesta al creatore,
indicando cosa è successo e quando. Non devi trovare file sul server o usare
il terminale. La [guida all’assistenza](DEBUG.md) spiega anche come raccogliere
i log se vengono richiesti.

| Cosa vedi | Cosa fare |
|---|---|
| Nessun account trovato | Scegli accesso manuale: l’account può esistere nell’app ma non in HA |
| Nessun dispositivo trovato in rete | Prosegui con l’account Mitsubishi; la MAC-597IF-E può non annunciarsi |
| Accesso non riuscito | Verifica le stesse credenziali nell’app MELCloud Home |
| Account valido ma nessuna pompa | Controlla account, tipo aria-acqua e proprietà; ospiti non ancora supportati |
| Storico non accessibile | Continua con i sensori disponibili; non equivale a zero guasti |
| Grafico vuoto | Attendi letture e verifica il Recorder; i dati non sono retroattivi |
| Temperatura non modificabile | Mantieni il monitoraggio e controlla app/display; non modificare la configurazione FTC |
| Esito del comando non noto | Non ripetere subito: il comando potrebbe essere arrivato |

Per segnalazioni usa le [issue del progetto](https://github.com/ThatsNotFullAuto/MelCloudHA/issues).
La repository è pubblica: non allegare password, token, backup HA o foto con
dati personali. Il report diagnostico omette le credenziali, ma contiene date
e dati tecnici: controllalo prima di condividerlo pubblicamente.

## Interpretare il nuovo report diagnostico

Nella 0.3.0 il JSON include `normalized_telemetry` per
ciascuna unità. Non crea altri sensori né cambia la plancia. `missing` significa
dato assente; `stale` indica una lettura acquisita da oltre tre minuti; `invalid`
nella validazione segnala un formato non utilizzabile. Uno zero valido resta zero.
`structural` conferma soltanto il formato, non l'accuratezza fisica del sensore.

La generazione è quella dichiarata esplicitamente dalla sorgente: non viene
dedotta dal modello dell'HydroTank. Il riconoscimento FTC4–FTC7 nel software
non garantisce dati disponibili su ogni impianto. Non occorre acquistare hardware
o cambiare configurazione. ESPHome e report ufficiali non sono ancora importabili.
Per P1 usa la [guida diagnostica](GUIDA_DIAGNOSTICA.md).

Nel consolidamento successivo il report segnala anche eventuali salvataggi
in attesa. In caso di errore storage non eliminare storico o integrazione:
conserva il report e segui la [procedura di ripristino](AGGIORNAMENTI.md).
La [procedura di primo collaudo reale](COLLAUDO_MELCLOUD_HOME.md) è preparata
per un'istanza HA di prova; non è stata eseguita durante lo sviluppo.

## Collaudo guidato nella 0.4.0

Dalla 0.4.0 è disponibile **Configura → Diagnostica → Collaudo diagnostico**: scelta
pompa e 20/60 minuti, sensori di avanzamento e tempo residuo, stop del solo
collaudo, report scaricabile dalla UI. Nessuna modifica alla pompa, nessun polling
aggiuntivo. Per prerequisiti, consenso ai numeri nel report e prima prova su HA
isolata seguire [Collaudo guidato](COLLAUDO_GUIDATO.md). Le dashboard esistenti non
vengono aggiornate automaticamente: aggiungere la vista dal nuovo YAML generato.

Il percorso è stato verificato sul frontend reale HA 2026.10.4 con dati
sintetici, anche su viewport smartphone e tema scuro. Non è un collaudo
dell'account Mitsubishi. La barra segue il sensore di avanzamento; tempi in
minuti e controlli di qualità rimangono distinti dal progresso temporale.

![Collaudo in esecuzione — UI reale, dati sintetici](images/diagnostics-collaudo-running.png)

![Avvio e durata — dati sintetici](images/diagnostics-collaudo-start.png)

Premere **Invia** per avviare. Seguire la vista Diagnostica; la barra si aggiorna
localmente ogni 30 secondi. Per fermare soltanto la raccolta usare il pulsante:

![Stop locale della raccolta — dati sintetici](images/diagnostics-collaudo-interrupted.png)

Al termine leggere esito e controlli, poi usare il download descritto sotto.

[Risultato completo](images/diagnostics-collaudo-complete.png) ·
[Risultato parziale](images/diagnostics-collaudo-partial.png).
Per scaricare: chiudere il wizard, aprire **⋮ dell'account → Scarica la diagnostica**.
Se esiste una sessione, il download contiene il report ristretto del Collaudo:
indicare separatamente la categoria dell'eventuale richiesta di assistenza.
