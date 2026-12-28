# MELCloud Diagnostics

<img src="custom_components/melcloud_diagnostics/brand/icon.png" alt="Casa azzurra con tre diamanti rossi e segnale diagnostico" width="112">

Diagnostica per Mitsubishi Ecodan in Home Assistant, tramite **MELCloud Home**.
Parte in **sola lettura**. Non richiede hardware aggiuntivo.

**Versione 0.9.0 — Ecodan e fonti locali facoltative.**

Il percorso solo cloud rimane completo. **Fonti locali sperimentali** consente
di associare esplicitamente due sensori HA conformi al [contratto dei kWh di
ieri](docs/FONTI_LOCALI.md). L’adattatore è disattivato di default. Le prove
usano dati sintetici. Nessuna verifica su hardware ESPHome o Asgard.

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

Le [temperature del circuito](docs/RELEASE_051.md) hanno orari indipendenti. Il COP giornaliero è il rapporto tra energia termica ed elettrica del report e può basarsi su stime.
Un report utente è stato analizzato offline per una singola unità. Restano
non verificate accuratezza fisica, causa P1 e compatibilità di tutti gli impianti.
Frontend verificato su HA Core **2026.10.4**; versioni CI effettive nei workflow.

## Inizia da qui

- [Collaudo diagnostico guidato](docs/COLLAUDO_GUIDATO.md): sessioni da 20/60 minuti,
  barra reale, timer, stop locale e rapporto tecnico esportabile.
- [Requisiti e compatibilità](docs/REQUISITI_E_COMPATIBILITA.md): versioni software,
  account, browser e stato effettivo del supporto FTC4–FTC7.

- [Energia, limiti dei dati, aggiornamento e ritorno alla 0.4.1](docs/RELEASE_050.md).

- [Installazione HACS e prima configurazione guidata](docs/GUIDA_UTENTE.md).
- [Plancia Ecodan: stato, temperature e guasti](docs/GUIDA_UTENTE.md#la-plancia-ecodan).
- [Aggiornamenti, changelog e conservazione dei dati](docs/AGGIORNAMENTI.md).
- [Debug guidato e report per l’assistenza](docs/DEBUG.md).
- [Changelog](CHANGELOG.md) e [release scaricabili](https://github.com/ThatsNotFullAuto/MelCloudHA/releases).
- [Limiti e dettagli tecnici](docs/DETTAGLI_TECNICI.md).

## Installa da HACS

In **HACS → menu ⋮ → Repository personalizzate**, aggiungi:

```text
https://github.com/ThatsNotFullAuto/MelCloudHA
```

Scegli categoria **Integrazione**, scarica **MELCloud Diagnostics** e riavvia
Home Assistant quando richiesto. Poi apri **Impostazioni → Dispositivi e
servizi → Aggiungi integrazione → MELCloud Diagnostics**.

Il wizard cerca account MELCloud Home già presenti in HA, propone il loro
riuso, cerca eventuali candidati locali ESPHome/Asgard e ti fa scegliere le
pompe associate all’account Mitsubishi. Non devi conoscere l’indirizzo IP.
I candidati in rete non sono identificazioni certe della MAC-597IF-E.

## Requisiti e compatibilità

- **Home Assistant Core ≥2026.10.4**, Python **≥3.14.2** nell'ambiente HA.
- **HACS** per l'installazione descritta; Internet e account **MELCloud Home**
  con unità aria-acqua già visibile nell'app. MELCloud classico non è intercambiabile.
- HA installa il client `aiomelcloudhome` della propria integrazione MELCloud Home
  anche se l’integrazione ufficiale non è configurata. Nessun hardware aggiuntivo
  o plugin frontend richiesto; per il Collaudo i controlli manuali devono essere spenti.
- Verificato su HA 2026.10.4, Python 3.14.3 e Chromium, anche viewport smartphone.
  FTC4–FTC7 hanno un modello testato sinteticamente, non compatibilità cloud/hardware
  certificata. [Matrice completa e limiti](docs/REQUISITI_E_COMPATIBILITA.md).

## Cosa ottieni

La 0.4.1 corregge le assenze dichiarate nel report: un campo presente senza
valore utilizzabile non diventa automaticamente assente nel cloud. Schema 1,
contatori normalizzati, ID e journal sono conservati. I metadati aggregati non
certificano la corrispondenza temporale fra ogni frame e ogni lettura.
Le etichette esplicite come `ftC7` sono riconosciute come `FTC7`, senza dedurre
capacità aggiuntive e senza cambiare il testo originale del sensore.

Temperature e impostazioni osservabili, stato operativo, codice guasto,
storico errori quando disponibile, ricorrenze P1, report esportabili e una
plancia nativa adatta a telefono e computer, senza schede aggiuntive.
La 0.4.0 aggiunge sessioni guidate, verifiche automatiche dei dati e inventario
delle informazioni mancanti. Il rapporto aiuta a ricostruire ciò che è osservabile,
senza sostituire la diagnostica di servizio FTC o l'app Mitsubishi.

Le modifiche sono **opzionali e manuali**: permesso separato, riepilogo prima/dopo,
**due conferme**, scadenza e ricontrollo dei valori. Nessun comando dalla plancia,
nessun reset e nessun reinvio automatico dopo un timeout. La mandata resta
esclusa dalle scritture nella prima versione.

## Screenshot dell'interfaccia

**Frontend Home Assistant reale, alimentato esclusivamente da dati sintetici.**
Catture della v0.4.0 su HA 2026.10.4. Le immagini non dimostrano
un collaudo con account Mitsubishi o impianto reale.

![Plancia Home Assistant con dati sintetici](docs/images/dashboard-preview.png)

| Configurazione guidata | Assistenza e report |
|---|---|
| [![Wizard reale con account demo](docs/images/wizard-preview.png)](docs/images/wizard-preview.png) | [![Assistenza nel frontend reale](docs/images/support-preview.png)](docs/images/support-preview.png) |

Apri un’immagine per vederla più grande. Nessun account o dato reale è mostrato.

### Collaudo diagnostico

![Collaudo in esecuzione nel frontend HA con dati sintetici](docs/images/diagnostics-collaudo-running.png)

| Avvio e durata | Completamento | Risultato parziale |
|---|---|---|
| [Avvio](docs/images/diagnostics-collaudo-start.png) | [Completato](docs/images/diagnostics-collaudo-complete.png) | [Errore di persistenza simulato](docs/images/diagnostics-collaudo-partial.png) |

Disponibili anche le catture [smartphone](docs/images/diagnostics-collaudo-running-mobile.png),
[tema scuro](docs/images/diagnostics-collaudo-running-mobile-dark.png) e
[stop manuale](docs/images/diagnostics-collaudo-interrupted.png).
La barra legge il sensore effettivo; il tempo è accelerato soltanto nel backend
demo per rendere ripetibili le prove. [Procedura di rigenerazione](docs/SCREENSHOT_COLLAUDO.md)
e [risultati della verifica frontend](docs/VERIFICA_FRONTEND_2026-10-30.md).

## Aggiornamenti

Le release numerate su GitHub alimentano gli aggiornamenti HACS, con changelog
e indicazione del riavvio. Aggiorna l’installazione esistente: non eliminarla e
ricrearla. Entità, credenziali e storico hanno identificativi/formati stabili;
le plance esistenti non vengono sovrascritte. Vedi la [procedura completa](docs/AGGIORNAMENTI.md).

## Progetto indipendente

Non è un’integrazione ufficiale Mitsubishi o Home Assistant. L’icona è un
emblema originale: casa azzurra, richiamo ai tre diamanti e segnale diagnostico;
non riutilizza il logo ufficiale Home Assistant.
Non sono inclusi APK, codice proprietario decompilato, credenziali o dati di un impianto reale.

I test automatici usano risposte sintetiche. L'analisi offline di un report utente
aggiunge evidenza circoscritta sulle letture, senza certificare tutti gli account
o il funzionamento fisico. Leggere P1 non ne dimostra la causa.

## Fondamenta FTC4–FTC7 nella 0.3.0

Il modello comune conserva valore, unità, fonte, generazione dichiarata,
disponibilità e timestamp. Il report aggiunge `normalized_telemetry`; le entità,
gli ID e il registro esistenti restano compatibili. Non aggiunge interrogazioni
cloud o comandi. La 0.2.1 resta disponibile come precedente versione stabile.

FTC4, FTC5, FTC6 e FTC7 sono rappresentabili nel modello: questo **non certifica
il trasporto MELCloud Home su ogni generazione**. ESPHome/CN105 e importazione
dei report Mitsubishi hanno soltanto contratti di estensione; nessun adattatore
locale o decoder SD/Bluetooth è operativo. Nessuna prova su impianto reale.

Consulta la [matrice e le fonti](docs/SORGENTI_E_COMPATIBILITA.md), il
[modello tecnico](docs/MODELLO_DIAGNOSTICO.md), la
[guida P1](docs/GUIDA_DIAGNOSTICA.md) e il
[rapporto di questo ciclo](docs/AUDIT_FTC_2026-10-30.md).

Il consolidamento incluso nella 0.3.0 aggiunge persistenza atomica verificata,
recupero dei commit in attesa e test di interruzione. Le notifiche HA restano
senza ricevuta; il registro persistente è la fonte per il recupero degli eventi.
Sono disponibili la [procedura di collaudo cloud](docs/COLLAUDO_MELCLOUD_HOME.md),
il [validatore offline](docs/VALIDAZIONE_DATI_CLOUD.md) e il
[rapporto di affidabilità](docs/AFFIDABILITA_E_COLLAUDO.md). Il collaudo reale
non è stato eseguito e richiederà autorizzazione separata.
