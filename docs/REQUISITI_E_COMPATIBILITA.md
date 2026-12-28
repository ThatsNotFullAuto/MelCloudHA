# Requisiti e compatibilità · 1.0.0-rc.2

**Candidata locale, stabile rinviata.** La combinazione prevista è Home
Assistant OS 18.4, Supervisor 2026.12.4, Core 2026.12.3 e Frontend 20261125.7.
Le prove locali eseguono il Core e il frontend indicati su Windows con dati
sintetici. Mancano la verifica sulla piattaforma OS e Supervisor completa,
il confronto con l’app Mitsubishi e l’osservazione sul campo.

## Requisiti per installare e usare l'integrazione

| Elemento | Requisito | Evidenza e limite |
|---|---|---|
| Home Assistant Core | **2026.10.4 o successivo** | Minimo dichiarato in `hacs.json`. Le versioni future richiedono altre prove. |
| Python | **≥3.14.2** nell'ambiente di HA | Prove con 3.14.11. HA OS e Container gestiscono il proprio Python. |
| HACS | Necessario per il percorso di installazione/aggiornamento descritto | Repository personalizzata di tipo Integrazione, asset `melcloud_diagnostics.zip`. Non è stato stabilito un ulteriore numero minimo HACS |
| Libreria cloud | `aiomelcloudhome` | HA usa la versione richiesta dal componente ufficiale incluso nel Core. Non forzare una versione manualmente. |
| Account | **MELCloud Home**, con unità aria-acqua visibile nell'app | MELCloud classico non è un trasporto intercambiabile. Guest buildings non supportati; permessi e risposte reali ancora da verificare |
| Connessione | HA deve poter raggiungere il servizio Mitsubishi tramite HTTPS e risolverne il DNS | Internet serve anche per scaricare integrazione/dipendenze. Nessun port forwarding o IP della pompa richiesto |
| Adattatore Mitsubishi | Unità già funzionante nel servizio MELCloud Home | Non esiste una lista di adattatori certificata da questo progetto; il modello del controller non dimostra da solo il supporto cloud |
| Interfaccia | Browser compatibile con HA | Edge, italiano e inglese, temi chiaro e scuro, desktop e telefono emulato |
| Hardware aggiuntivo | **Nessuno** | Asgard, ESPHome, MQTT e strumenti Mitsubishi non sono richiesti |

HACS e il riavvio di Home Assistant sono passaggi dell'installazione. Non servono
SSH, terminale o Python per avviare il Collaudo o scaricare il rapporto. Non sono
richieste schede frontend personalizzate, Mushroom o card-mod. Playwright e i
pacchetti in `tools/frontend-demo-requirements.txt` servono soltanto allo sviluppo,
non devono essere installati su Home Assistant dagli utenti.

Per la configurazione iniziale servono le credenziali MELCloud Home, oppure il
riuso esplicito di un account già configurato nell'integrazione ufficiale HA.
Il Collaudo usa la config entry esistente senza chiedere altre credenziali.
Non eliminare l'integrazione ufficiale funzionante.

## Prerequisiti del Collaudo

- Integrazione caricata e unità selezionabile fra quelle già configurate.
- **Controlli manuali disabilitati** per l'intera sessione. L'avvio viene rifiutato
  se abilitati; una loro successiva abilitazione invalida e arresta la raccolta.
  Le opzioni non vengono cambiate automaticamente.
- Prima prova autorizzata su HA isolata, backup verificato, spazio disco libero
  e possibilità di controllare CPU/RAM/Recorder, normali letture e app Mitsubishi.
- Non avviare due copie Diagnostics sul medesimo account per duplicare il polling.
- Durata **20 o 60 minuti**; 24 ore non disponibili. Una sessione e un risultato
  per config entry; esportare il precedente prima di autorizzarne la sostituzione.

Non è stata misurata una soglia minima universale di CPU/RAM o spazio disco.
I limiti logici sono coda 4, 75 campioni, 128 eventi/guasti/percorsi per categoria
e report 1 MiB; non equivalgono a un limite RSS dell'intero processo HA. Un errore
storage arresta il solo Collaudo: dopo un crash sono garantibili soltanto i dati
già confermati, nei limiti del disco e del backup. Vedi [isolamento](COLLAUDO_GUIDATO.md).

## Compatibilità verificata del software

| Core | Client previsto dal Core | Prova separata con client 0.3.1 |
|---|---|---|
| 2026.10.4 | 0.3.0 | Suite del componente personalizzato |
| 2026.12.3 | 0.3.3 | Suite del componente personalizzato. Le piattaforme ufficiali richiedono una versione più recente. |

Il manifest usa `after_dependencies` per `melcloud_home`. Il componente
ufficiale può essere configurato in parallelo. Le prove di convivenza usano
i client previsti dal rispettivo Core, preinstallati. La versione 0.3.1 non
espone `ATWOperationMode.LEGIONELLA_PREVENTION`, utilizzato dalla piattaforma
`climate` ufficiale del Core 2026.12.3. La risoluzione automatica delle dipendenze in
una nuova installazione HA OS resta da controllare.

Il banco prova avvia istanze temporanee di Home Assistant con due unità
sintetiche e risposte simulate. Controlla installazione, aggiornamento,
ripristino con backup, ID, storico, permessi, plance e rimozione. Il frontend
nativo 20261125.7 presenta le viste in Edge con registro e risposte WebSocket
simulate. Sono inclusi i formati 1440 × 1000 e 390 × 844. Non sono stati
provati un telefono fisico, l’app Companion o l’accesso a un account reale.

Per la stabile mancano anche una giornata conclusa con riscaldamento e ACS e
sette giorni consecutivi della candidata su un impianto autorizzato. La
procedura di [ripristino](AGGIORNAMENTI.md) richiede un backup verificato.

### Verifiche storiche precedenti alla candidata

| Ambito | Verifica effettiva | Cosa non dimostra |
|---|---|---|
| Core 2026.10.4 / Python 3.14.3 | Suite sintetica e vero frontend HA Linux/WSL | Funzionamento con API/account reale o benchmark sull'hardware domestico |
| CI pinned / latest | Ogni job registra la versione HA risolta | Se entrambi risolvono 2026.10.4, è una sola versione HA verificata, non due |
| Desktop | Viewport 1440×1000, Chromium, temi chiaro/scuro | Altri browser o verifica completa di accessibilità |
| Smartphone | Viewport 390×844, stessa UI reale, chiaro/scuro | Telefono fisico, Safari/iOS, Android WebView o companion app |
| Aggiornamento da 0.3.0 | Config entry 1.1 e journal storage 1 preservati, test sintetici | Upgrade/downgrade completo su un'installazione reale |
| Dashboard esistenti | Non sovrascritte; nuova vista solo dal generatore YAML | Installazione automatica della vista nelle plance personalizzate |
| Integrazione ufficiale `melcloud_home` | Nessuna modifica alle sue config entry o ai suoi intervalli | Coesistenza sullo stesso account verificata sul campo |

I test Python su Windows non sono una dichiarazione di supporto a installazioni
HA di produzione su Windows. Il frontend completo è stato eseguito su Linux/WSL;
il comportamento sulle piattaforme HA dell'utente richiede la prova progressiva.
Versioni e risultati della verifica sono nel [rapporto frontend](VERIFICA_FRONTEND_2026-10-30.md).

## Compatibilità FTC4–FTC7 e sorgenti

Le etichette esplicite FTC4–FTC7 sono riconosciute anche con maiuscole miste
e spazi esterni (ad esempio `ftC7`). È una dichiarazione del cloud, non una
verifica fisica. Modello dell'unità e firmware non determinano la generazione.
Il sensore mostra ancora il testo originale. I vecchi report `unknown` non
vengono riclassificati senza nuove acquisizioni.

| Generazione | Modello diagnostico | MELCloud Home per quella generazione | CN105/Asgard locale | Importazione SD/report di servizio |
|---|---|---|---|---|
| FTC4 | Implementato, fixture sintetiche | **Unknown** sull'impianto reale | Non implementata | Non implementata |
| FTC5 | Implementato, fixture sintetiche | **Unknown** sull'impianto reale | Non implementata | Non implementata |
| FTC6 | Implementato, fixture sintetiche | **Unknown** sull'impianto reale | Non implementata | Non implementata |
| FTC7 | Implementato, fixture sintetiche | **Unknown** sull'impianto reale | Non implementata | Non implementata |

Il trasporto MELCloud Home è implementato; non è certificato per ogni FTC,
firmware, modello o adattatore. Il software non deduce la generazione dal solo
nome dell'HydroTank. Le capacità dichiarate da progetti upstream sono evidenze
documentali distinte, non funzioni operative di questa integrazione: consultare
[matrice e fonti tecniche](SORGENTI_E_COMPATIBILITA.md).

MAC-597IF-E è il riferimento del futuro collaudo MELCloud Home, non una prova già
ottenuta. La coesistenza/proxy MAC-597IF-E con Asgard è **sconosciuta**. Non viene
consigliato un acquisto come sicuramente compatibile.

## Dati e limiti diagnostici

Temperature, stati, modalità, errori e storico dipendono da quello che il cloud
espone e dai permessi. Lo storico inaccessibile non equivale a zero guasti;
valori assenti o sconosciuti non diventano zero. Timestamp di acquisizione non
sono automaticamente gli istanti fisici degli eventi.

La causa degli episodi P1 non è identificata. Lettura e selezione TH1A/TH1B,
presenza del sensore selezionato, firmware e configurazione FTC completa non
sono verificate. Nessun decoder SD, Bluetooth o CN105, nessun comando operativo
aggiuntivo e nessuna correzione automatica. Le credenziali conservano i privilegi
dell'account: la modalità read-only è una separazione software.

[Installazione](GUIDA_UTENTE.md) · [Release 0.4.1 e ripristino](RELEASE_041.md) ·
[Primo collaudo di 20 minuti](COLLAUDO_GUIDATO.md).
