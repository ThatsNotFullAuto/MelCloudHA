# MELCloud Diagnostics

<img src="custom_components/melcloud_diagnostics/brand/icon.png" alt="Casa azzurra con tre diamanti rossi e segnale diagnostico" width="112">

Diagnostica per Mitsubishi Ecodan in Home Assistant, tramite **MELCloud Home**.
Parte in **sola lettura**. Non richiede hardware aggiuntivo.

**1.0.0-rc.3 · candidata locale non pubblicata.** Non è disponibile tramite
HACS o GitHub Releases. La versione stabile è rinviata. Le prove usano dati sintetici con Home Assistant Core 2026.10.4 e
2026.12.3 e Frontend 20261125.7. Restano da verificare la combinazione con
Home Assistant OS 18.4 e Supervisor 2026.12.4, l’app e l’impianto.

## Come iniziare

- **Aggiornamento alla RC2** · Per ricevere la prerelease, abilita e accendi
  l’interruttore delle versioni beta di HACS per MELCloud Diagnostics.
  Conserva un backup verificato e lo ZIP precedente. Segui la
  [procedura di aggiornamento e ripristino](docs/AGGIORNAMENTI.md).
- **Prima installazione** · In HACS aggiungi il repository personalizzato
  `https://github.com/ThatsNotFullAuto/MelCloudHA` nella categoria Integrazione.
  Dopo il riavvio apri **Impostazioni → Dispositivi e servizi → Aggiungi integrazione**.
  Per un aggiornamento conserva la voce esistente.
- **Account** · Occorre un’unità aria-acqua già visibile in MELCloud Home.
  Puoi autorizzare il riuso dell’account configurato nell’integrazione ufficiale.
  Lascia al Core la scelta della versione di `aiomelcloudhome`.
  [Requisiti e compatibilità](docs/REQUISITI_E_COMPATIBILITA.md) · [Guida utente](docs/GUIDA_UTENTE.md).

## Quattro viste native

Apri **Configura → Aggiungi una vista**. Scegli una pompa e copia lo YAML
nell’editor della singola vista vuota. Le plance esistenti rimangono invariate.
Le viste usano gli ID del registro e non contengono pulsanti di comando.

| Vista | Cosa controllare |
|---|---|
| [Panoramica su telefono](docs/images/rc-overview-mobile.png) | Modalità, errore attivo, stato cloud e ora dell’ultima lettura |
| [Efficienza](docs/images/rc-efficiency.png) | COP complessivo e per servizio, kWh, stime, coperture e costi |
| [Cronologia in tema scuro](docs/images/rc-history-dark.png) | Ore miste, intervalli mancanti, temperature e differenza tra mandata e ritorno |
| [Assistenza](docs/images/rc-support.png) | Registro guasti, motivi degli avvisi e Collaudo della pompa selezionata |

![Vista Efficienza con dati sintetici nel frontend di Home Assistant](docs/images/rc-efficiency.png)

Nell’esempio sintetico il consumo elettrico è 10 kWh. Di questi, 6 vanno al
riscaldamento e 2 all’acqua calda sanitaria (ACS). Restano 2 kWh senza
attribuzione sicura. Il calore totale è 32 kWh, quindi il COP complessivo è
3,20 e la copertura dell’attribuzione è 80%. Per il giorno precedente si
conoscono i totali, ma mancano elementi per ripartirli fra i due servizi.

## Leggere e conservare i risultati

### Avvisi e riepilogo

In **Configura → Soglie e avvisi** puoi attivare le notifiche locali di Home
Assistant. Di base restano spente. Guarda prima le prove nei cinque sensori
dedicati. Un calo del COP deve ripetersi per due giorni conclusi rispetto alla
mediana di almeno tre giorni confrontabili. Ricariche ACS e attività brevi
richiedono una sequenza continua. Le attività osservate non misurano gli avvii
del compressore. Una perdita di connessione riguarda la continuità dei dati.
Le indicazioni statistiche restano separate dal registro guasti.

La deduplicazione per unità e regola vale fino al riavvio o alla ricarica
dell'integrazione. Al rientro la notifica viene chiusa. La sola sospensione
non prova il rientro. **Riepilogo statistico** genera un JSON da copiare solo
dopo selezione e consenso, senza trasmissioni né modifiche al Collaudo.

### Periodi e tariffe

In **Configura → Periodo e tariffe** scegli due date incluse oppure lascia entrambe
vuote. Puoi inserire una riga per decorrenza nel formato `AAAA-MM-GG prezzo valuta`.
Il prezzo è per kWh elettrico dalla mezzanotte locale e vale per le unità della voce.
Tariffe e intervalli si eliminano svuotando i campi. Un costo parziale considera solo
le date coperte dal prezzo. Valute diverse non vengono sommate. Nessun costo fisso.

I sensori di periodo coprono 7 giorni, 30 giorni, mese, anno e date personalizzate.
Il COP divide le somme sui giorni con coppie utilizzabili. Gli attributi indicano
anche i singoli kWh disponibili, la copertura sui giorni conclusi e il costo stimato.
Il sensore Archivio energia indica primo giorno, età delle letture e stato del recupero.
**Recupera lo storico energia** richiede fino a sette giorni passati di una sola unità,
saltando quelli completi. Ripeti dopo un limite API o una pausa del Collaudo.

L’archivio separato `.storage/melcloud_diagnostics.energy.<entry_id>` conserva
90 giorni di dettaglio e i riepiloghi del mese in corso e dei 23 precedenti.
Se risulta illeggibile, conserva il file e ripristina il backup coerente ad HA fermo.
Le letture correnti e il registro guasti proseguono.

### Origine dei dati e precisione

[Disponibilità dei dati e confronto con MelPump](docs/MELCLOUD_HOME_E_MELPUMP.md).
L’integrazione usa la sessione Mitsubishi già aperta. Nessuna chiamata a MelPump.
Un COP per servizio stimato richiede ore chiuse con entrambe le letture e attività
nota per tutta l’ora. L’attesa inclusa è indicata. I periodi misti, il raffrescamento,
l’antigelo, l’antilegionella e le lacune rimangono nel residuo. Copertura al 100%
indica che è stato attribuito tutto il consumo disponibile, anche durante una giornata
parziale. Non aggiungere i sottoinsiemi al totale della stessa pompa in Energia.

Lo stato di attribuzione contiene cronologia UTC e inventario delle serie note.
La temperatura esterna ha il proprio orario. Il ΔT richiede due letture entro 90 minuti,
distanti al massimo 5 minuti. Imposta il fuso HA come quello dell’unità. Un identificatore
di fuso esplicitamente diverso sospende i report per evitare di mescolare giorni.

Il COP mantiene il rapporto originale fino alla visualizzazione. Usa entrambi i totali
giornalieri o le somme sulle stesse ore. Se manca una coppia valida conserva i singoli
kWh e spiega il motivo negli attributi. Uno scarto superiore a 0,051 kWh tra totale
e ore è segnalato. La tolleranza preesistente ammette l’arrotondamento del report.
Controlla le automazioni con confronti numerici esatti e gestisci lo stato sconosciuto.

### Fonti locali facoltative

**Fonti locali sperimentali** consente di associare due sensori HA conformi
al [contratto dei kWh di ieri](docs/FONTI_LOCALI.md). L’adattatore è disattivato
di default e funziona in sola lettura. Se uno dei due sensori viene meno, il
COP locale perde la validità anche durante un’interruzione del cloud.
Le prove sono sintetiche. Nessuna verifica su hardware ESPHome o Asgard.

### Collaudo e controlli manuali

Il [Collaudo guidato](docs/COLLAUDO_GUIDATO.md) dura 20 o 60 minuti e richiede
i controlli manuali spenti. Il rapporto descrive ciò che si è potuto osservare.
Un codice P1 da solo non ne dimostra la causa.

Le modifiche manuali già previste restano facoltative e richiedono permesso
separato, riepilogo, due conferme e ricontrollo. Nessun reset, modifica
automatica o reinvio dopo un timeout. La mandata resta esclusa dalle scritture.

### Diagnostica nativa per dispositivo

Apri **Impostazioni → Dispositivi e servizi → Dispositivi**, scegli il singolo
dispositivo Ecodan e usa **⋮ → Scarica diagnostica**. Questo rapporto nativo
è distinto da **Scarica diagnostica** nel menu dell’integrazione, che riguarda
la voce MELCloud Diagnostics, e dal rapporto dedicato al Collaudo.
Il rapporto include il contesto corrente del dispositivo. Se l’unità risulta
connessa, il contesto è recente e il Collaudo è inattivo, il download può
chiedere una lettura monitor ATW usando la sessione già aperta. Non aggiunge
polling periodico né invia comandi.

Il report può indicare le serie trovate nei report acqua ed energia già
ricevuti. Non recupera nuovi report. La potenza nominale di una resistenza
non dice se sia accesa. La temperatura di mandata non indica la portata.
Il report segnala possibili campi utili [con il loro grado di attendibilità](docs/ENTITA.md#diagnostica-nativa-di-un-dispositivo).
I vecchi Collaudi restano invariati. Non vengono create nuove entità.

## Riferimenti

- [Entità, unità e attributi](docs/ENTITA.md) · [Dettagli tecnici](docs/DETTAGLI_TECNICI.md) · [Verifiche locali della candidata](docs/VALIDAZIONE_RC.md)
- [Compatibilità FTC4–FTC7](docs/SORGENTI_E_COMPATIBILITA.md) · [Modello dei dati](docs/MODELLO_DIAGNOSTICO.md) · [Guida P1](docs/GUIDA_DIAGNOSTICA.md)
- [Debug e assistenza](docs/DEBUG.md) · [Validatore offline](docs/VALIDAZIONE_DATI_CLOUD.md) · [Procedura di collaudo cloud](docs/COLLAUDO_MELCLOUD_HOME.md)
- [Note delle versioni](https://github.com/ThatsNotFullAuto/MelCloudHA/blob/main/CHANGELOG.md) · [Release pubblicate](https://github.com/ThatsNotFullAuto/MelCloudHA/releases)
- [Schermate storiche del Collaudo 0.4.0](docs/SCREENSHOT_COLLAUDO.md) · [Verifica precedente](docs/VERIFICA_FRONTEND_2026-10-30.md)

Progetto indipendente da Mitsubishi e Home Assistant. L’icona è un emblema
originale. Le prove sintetiche orientano l’interpretazione dei report. La
verifica fisica richiede misure indipendenti.
