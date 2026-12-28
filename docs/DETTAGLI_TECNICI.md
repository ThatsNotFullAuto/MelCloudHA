# MELCloud Diagnostics — Home Assistant

Versione **1.0.0-rc.4**, per Mitsubishi Ecodan tramite **MELCloud Home**.
È una prerelease. Consulta le [prove e i limiti](REQUISITI_E_COMPATIBILITA.md).
Acquisizione diagnostica di sola lettura predefinita, con modifiche manuali
opzionali vincolate a due conferme distinte. Non richiede Asgard.

È un prototipo verificato con dati sintetici, non ancora collaudato con
l'account o l'impianto reale. Non è l'integrazione ufficiale Home Assistant.

## Cosa è implementato

- Calcolo del COP sui due totali coerenti o sulle stesse ore. Le ore
  con più attività, lacune e servizi diversi restano nel residuo. La copertura
  riguarda il consumo elettrico attribuito sul totale valido. Il rapporto
  conserva la precisione fino al formato di visualizzazione.
- Salvataggio atomico dello storico energia in
  `.storage/melcloud_diagnostics.energy.<entry_id>`, separato da guasti e
  Collaudo. Dettaglio di 90 date, riepiloghi per il mese corrente e i 23
  precedenti. Gli orari sono in UTC e i giorni seguono il fuso locale.
  La rettifica di uno stesso intervallo sostituisce i kWh di quella fonte.
  Il recupero manuale riguarda fino a sette giorni e si arresta su errore o pausa.
- Le ore presenti in una sola serie non invalidano i totali giornalieri. Il
  giorno concluso resta `partial`, contribuisce al COP di periodo ed è escluso
  dai confronti delle regole. Il calore senza consumo resta nel residuo.
- I campioni in kW interi si riconoscono da almeno quattro valori orari
  multipli di 1/60 kWh, di cui almeno uno non multiplo di 0,05. Ogni ora attiva
  può nascondere fino a 1 kWh per direzione. Da qui derivano `cop_min` e `cop_max`.
- Il COP di periodo divide le somme di energia su giorni abbinati. I kWh
  disponibili separatamente restano leggibili. Le tariffe decorrono dalla
  mezzanotte locale e valgono nella valuta indicata. Un prezzo mancante
  produce una copertura parziale o un costo sconosciuto.
- La regola COP usa due giorni conclusi e almeno tre precedenti nei 30
  giorni di calendario. Richiede la stessa fonte e tipologia di energia,
  copertura almeno 80%, differenza di copertura entro 10 punti, temperatura
  esterna entro 2 °C e mandata entro 3 °C. La soglia iniziale di calo è 20%
  rispetto alla mediana. Un nuovo avvio interrompe le sequenze di attività.
  Le regole non scrivono nel registro dei guasti. Le notifiche sono facoltative.
- I [sensori](ENTITA.md) vengono risolti tramite registro. Le quattro viste
  aggiuntive sono YAML da importare manualmente. Le plance salvate non vengono
  aggiornate dal codice.
- Configurazione dall'interfaccia HA e riautenticazione.
- Lettura delle unità aria-acqua di proprietà dell'account ogni 60 secondi.
- Con HTTP 429 le letture rispettano `Retry-After` in secondi o come data
  HTTP. Il limite generale vale anche per i report. Le pause specifiche
  di energia e acqua restano separate. Un 503 con ritardo esplicito rinvia
  la successiva richiesta. La riapertura di una sessione non recupera
  le pause in memoria di quella precedente.
- Temperature ambiente e ACS, setpoint osservati, metodo di regolazione
  per zona, stato operativo, codice guasto, errore attivo, connessione,
  abilitazione macchina, forzatura/inibizione ACS, RSSI e modello FTC
  quando forniti dal cloud. Zona 2 solo se compare nei dati.
- Lettura dello storico errori ogni 15 minuti, se autorizzato e disponibile.
- Ultimo errore, descrizione, date di comparsa/cessazione e conteggio dei
  P1 conosciuti negli ultimi 30 giorni. Uno storico non disponibile non
  viene mostrato come zero guasti.
- Registro persistente dei guasti, aggiornamento della loro cessazione,
  deduplicazione e conservazione anche se il cloud restituisce poi meno dati.
- Snapshot dei valori disponibili alla rilevazione di un errore e registro
  delle variazioni osservate di metodo di regolazione e setpoint.
- Evento HA `melcloud_diagnostics_observation` per notifiche/automazioni.
- Esportazione tramite **Scarica diagnostica** dell'integrazione, senza
  password, token, nome dell'abitazione o UUID delle unità.

Gli snapshot sono acquisiti quando il software osserva il guasto, non
necessariamente nell'istante fisico del guasto. I dati cloud possono essere
ritardati. I valori assenti restano sconosciuti; non diventano 0 °C o “nessun errore”.

## Installazione per una prima verifica in sola lettura

Requisito di riferimento: **Home Assistant 2026.10.4**, Python >= 3.14.2.
Non sostituire file della componente ufficiale `melcloud_home`.

1. Copiare `custom_components/melcloud_diagnostics` nella directory
   `config/custom_components/` dell'istanza HA scelta.
2. Riavviare HA.
3. Aggiungere **MELCloud Diagnostics** da Impostazioni → Dispositivi e servizi.
4. Inserire email e password MELCloud Home nella UI HA, non in file del
   repository o nella chat. Il campo password è mascherato.
5. Lasciare disabilitata l'opzione per le modifiche. Verificare dati,
   metodo di regolazione e disponibilità storico; scaricare la diagnostica
   per il confronto con il display/MELCloud Home.

L'account deve essere quello di **MELCloud Home**, non del servizio MELCloud
precedente. La prima versione considera le unità negli edifici di proprietà
(`buildings`); non include `guestBuildings`.

HA conserva le credenziali nella config entry secondo il normale modello
di questa integrazione: non è un archivio segreti separato. Proteggere
accesso amministrativo e backup. Il codice non stampa credenziali o token.

L'eventuale integrazione ufficiale esistente mantiene i suoi comandi:
la nostra modalità di sola lettura si applica solo a **MELCloud Diagnostics**.

## Modifiche opzionali con doppia conferma

Non vengono create entità `climate`, `number`, `select`, `switch` o azioni
di comando che possano aggirare il percorso di conferma.

In **Configura** dell'integrazione:

1. Aprire **Permessi di controllo** e abilitare le modifiche manuali.
   Questa abilitazione da sola non invia comandi e non vale come conferma.
2. Aprire **Proponi modifica setpoint**, scegliere unità, parametro e valore.
3. Prima schermata: confrontare valore corrente, nuovo valore e limiti,
   selezionare esplicitamente la casella e proseguire. Nessun comando inviato.
4. Seconda schermata: verificare di nuovo la stessa modifica, selezionare
   la seconda casella e proseguire. Solo adesso può essere inviato un comando.

Entrambe le caselle partono deselezionate. Una proposta vale 120 secondi
complessivi ed è legata al flusso UI, all'unità, al parametro e al valore.
Un token già usato non può essere riutilizzato. Il riavvio, il reload o la
disabilitazione del controllo invalidano le proposte ancora pendenti.

Prima di ciascuna conferma operativa viene riletta l'unità; se il valore,
la modalità rilevante o i limiti sono cambiati, la proposta viene rifiutata.
Connessione e assenza di guasti devono essere esplicite nei dati.

Parametri ammessi nella prima versione:

| Parametro | Condizioni |
|---|---|
| `SetTankWaterTemperature` | ACS presente, limiti e passo dichiarati |
| `SetTemperatureZone1` | Metodo HeatRoomTemperature o CoolRoomTemperature |
| `SetTemperatureZone2` | Come sopra e Zona 2 confermata dalle capabilities |

**I setpoint di mandata non sono ancora scrivibili.** L'impianto descritto
nell'handoff usa probabilmente la regolazione in mandata: in quel caso
le modifiche ai setpoint di zona vengono intenzionalmente rifiutate.
Non è corretto applicare all'acqua gli stessi limiti usati per la temperatura
ambiente. Servono dati reali per validare i limiti appropriati prima di estenderli.
Anche l'ACS viene rifiutata se il cloud non fornisce limiti e passo utilizzabili.

Esclusi reset errori, cancellazioni, commutazione caldo/freddo, protezioni,
antilegionella, commissioning, sensori FTC, relè, scritture Asgard e comandi liberi.

Ogni tentativo viene registrato prima dell'invio. Nessun reinvio automatico
in caso di timeout e nessun rollback automatico. Esiti:

- `pending`: intenzione salvata; se HA è stato interrotto, non è noto se
  l'invio sia iniziato. Nessuna ripresa automatica al riavvio.
- `outcome_unknown`: invio fallito o timeout; il comando potrebbe essere
  stato applicato. Controllare l'impianto prima di crearne un altro.
- `accepted_unverified`: il server ha accettato, ma la lettura successiva
  non ha confermato il valore.
- `observed_requested_value`: la lettura cloud successiva mostra il valore
  richiesto; non dimostra da sola l'esecuzione fisica.
- `cancelled_before_send`: controllo revocato o proposta scaduta durante
  il salvataggio dell'intenzione; comando non inviato.

Non è disponibile un aggiornamento atomico condizionato lato server:
una modifica esterna può intervenire tra l'ultima lettura e l'invio.
Il vincolo è applicativo; il token Mitsubishi mantiene i privilegi originali.
La doppia conferma non protegge da codice ostile con accesso amministrativo a HA.

## Notifica di un errore osservato

Esempio da adattare al proprio servizio di notifica:

```yaml
alias: Ecodan - nuovo errore osservato
triggers:
  - trigger: event
    event_type: melcloud_diagnostics_observation
    event_data:
      type: active_fault
actions:
  - action: persistent_notification.create
    data:
      title: "Errore Ecodan"
      message: "Codice osservato: {{ trigger.event.data.code }}"
```

Altri tipi: `setting_changed` e `cloud_fault_added`. Il caricamento iniziale
dello storico non genera una raffica di notifiche su guasti vecchi.
Una variazione osservata non identifica chi l'ha effettuata e non viene
automaticamente etichettata come errore di configurazione.

## Persistenza e limiti diagnostici

Registro in `.storage/melcloud_diagnostics.<entry_id>` nell'istanza HA.
Conserva tutti i guasti importati, le ultime 1000 osservazioni per unità e
gli ultimi 1000 tentativi di comando. Il file contiene dati tecnici e date,
non password o token. Includerlo nei backup e scaricare report periodici
se si desidera conservare tutte le osservazioni oltre questi limiti.
La rimozione dell'integrazione non cancella automaticamente questo registro.

- Storico cloud e storico completo FTC non sono dimostrati equivalenti.
- Le date senza fuso orario vengono rifiutate invece di indovinare il fuso;
  lo storico sarà indicato non disponibile se la risposta usa quel formato.
- Non è implementata una baseline di commissioning certificata dal tecnico.
- Non è dimostrata la lettura della selezione TH1A/TH1B: P1 viene registrato,
  non diagnosticato automaticamente come sensore guasto o configurazione errata.
- Mancano segnali diretti per avvii del compressore e portata. La sola
  differenza di temperatura non determina la potenza.

## Estensione Asgard

Il modulo `core/sources.py` definisce il confine delle sorgenti. Il decoder
CN105 e il firmware Asgard non sono incorporati nell'integrazione.
L’adattatore sperimentale usa il [contratto per sensori locali](FONTI_LOCALI.md).
Le variazioni delle due entità scelte e il cambio di giorno restano indipendenti
dal coordinatore cloud. I valori locali non riscrivono i report Mitsubishi.

Prima dell'hardware restano da confermare proxy MAC-597IF-E, continuità
MELCloud Home, dati disponibili in proxy e firmware diagnostico adeguato.
Non sono necessari acquisti per provare la parte cloud.
Audit: [repository Asgard](https://github.com/gekkekoe/esphome-ecodan-hp).

## Sviluppo e verifiche

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install aiomelcloudhome==0.3.3 homeassistant==2026.12.3 pytest pytest-asyncio ruff
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/ruff.exe check custom_components tests tools
.venv/Scripts/python.exe tools/build_release.py
```

Test su dati sintetici: gate di conferma, scadenza/replay/concorrenza,
variazione dei valori, timeout e assenza di retry; allowlist trasporto;
storico e dati mancanti; classi/schema di flusso HA, entità e coordinator.
Non sono prove live contro Mitsubishi, né una verifica completa del frontend
HA su browser o della gestione dell'impianto fisico. Nessuna scrittura reale
è stata usata per lo sviluppo.

Autenticazione riutilizzata da `aiomelcloudhome`. Endpoint aggiuntivi
ricostruiti dall'APK mediante analisi statica e implementati separatamente,
senza includere codice proprietario decompilato nel pacchetto distribuibile.
L'APK proviene da un mirror e la firma non è stata confrontata con un
certificato Mitsubishi ufficiale: il protocollo resta da validare sul servizio.

## Incremento multi-sorgente incluso nella 0.3.0

`Snapshot`, sorgente cloud, sensori, frequenze 60 secondi/15 minuti e storage
HA versione 1 rimangono i contratti precedenti. `core/cloud_telemetry.py` è una
trasformazione pura: produce `Observation` senza I/O, autenticazione o accesso al
writer. Il coordinator espone `telemetry` dopo un poll riuscito. Il report
normalizza anche gli snapshot disponibili e segnala i valori più vecchi di 180
secondi come `stale`; questa è una politica software di tre poll, non un limite
termico Mitsubishi. Un errore cloud resta nello stato acquisizioni; non trasforma
un valore precedentemente noto in zero.

Le osservazioni normalizzate sono solo in memoria/report. Il registro conserva
guasti e variazioni nella struttura esistente; non viene introdotto un archivio
continuo delle misure. Campi nulli non alterano la baseline dell'ultimo stato noto.
Non viene ancora alimentato il registro da sorgenti locali.

Contratti, scelta dei timestamp e confronto sono descritti nel
[modello diagnostico](MODELLO_DIAGNOSTICO.md). Le capacità documentali sono nella
[matrice delle sorgenti](SORGENTI_E_COMPATIBILITA.md); non sono autorizzazioni
ad attivare trasporti o richieste service.

## Consolidamento della persistenza incluso nella 0.3.0

`storage.JournalStore` mantiene chiave e involucro HA storage 1, usa scritture
atomiche e verifica su disco i dati salvati. È necessario perché Store HA nella
versione di riferimento può limitarsi a loggare alcuni errori di scrittura.
Un file non valido viene preservato e segnalato, senza ripartenza da registro vuoto.

Il coordinator modifica una copia del journal e adotta i risultati solo dopo
conferma. Errori/timeout mantengono il commit in memoria; il recupero precede
nuove chiamate cloud. I nuovi guasti storici notificati sono conservati anche
nelle osservazioni, con `event_id` e `observed_at`. Lo storico iniziale continua
a non emettere notifiche retroattive. Valori mancanti, placeholder, codici
con diversa capitalizzazione e setpoint equivalenti numericamente non simulano
variazioni. Snapshot precedenti all'ultima osservazione non arretrano la baseline.

ID delle entità, dati raw dello Snapshot, trasporto e frequenze rimangono quelli
precedenti. Non cambia il codice del controllo opzionale; solo la callback audit
beneficia del medesimo confine di commit. Test confermano che un audit fallito
impedisce l'invio e non riprende automaticamente il comando.

Vedi [rapporto affidabilità](AFFIDABILITA_E_COLLAUDO.md),
[verifica offline](VALIDAZIONE_DATI_CLOUD.md) e [collaudo](COLLAUDO_MELCLOUD_HOME.md).

## Versione 0.4.0: sessione di collaudo isolata

Aggiunta nella 0.4.0. `test_manager.py` osserva il normale
coordinator senza client cloud, writer o gate. Il callback pre-parser produce
metadati limitati; la consegna post-poll usa `put_nowait` su coda 4. Riduzione,
validazione, esportazione e persistenza del report lavorano fuori dai lock del
journal, in executor HA. Il journal principale conserva schema/chiave e ID.

`core/test_privacy.py` applica allowlist/alias di sessione; `core/test_session.py`
definisce report e controlli deterministici. `test_entities.py` e `button.py`
espongono solo stato/timer e stop locale. Storage separato HA 1/report 1, 1 MiB,
75 campioni, 128 eventi/guasti/percorsi; durate 20/60 minuti. Tick 30 s senza I/O
o GET. Corruzione, timeout e circuit breaker sono locali al collaudo.

Dettagli, compromessi di persistenza e limiti verificati nella
[guida di isolamento e collaudo](COLLAUDO_GUIDATO.md). Nessun nuovo requisito
Python, endpoint Mitsubishi, controllo termico o trasporto CN105.

## Verifica del frontend locale

HA Core 2026.10.4 e il suo frontend sono stati eseguiti in Linux con trasporto
sintetico, senza alterare il codice HA. Verificati flow, tile/bar-gauge, timer,
stop, download autenticato, reload e interruzione per permessi di controllo.
Le durate dei sensori sono in minuti; il report conserva secondi. I controlli
persistiti, visualizzati ed esportati condividono la stessa funzione di
valutazione, inclusi errori storage. Nove regressioni aggiunte, 220 test totali.
[Rapporto frontend](VERIFICA_FRONTEND_2026-10-30.md). Nessuna verifica fisica
dell'impianto o benchmark sul sistema domestico.
