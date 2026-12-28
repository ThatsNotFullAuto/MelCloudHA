# Prove locali della candidata

La verifica riguarda esclusivamente istanze temporanee e dati sintetici. Il
repository non contiene backup di Home Assistant o acquisizioni dell’impianto.

La 1.0.0-rc.1 è stata scartata. Il primo salvataggio del Collaudo rifiutava
la versione del componente. La 1.0.0-rc.2 ammette il formato di candidata
nel solo campo `environment.integration`. Le altre correzioni riguardano il
giorno di ciascuna serie, la revoca della temperatura esterna discordante,
il rispetto delle pause del servizio e il [filtro del rapporto](DEBUG.md).
Ripetere le verifiche sullo stesso pacchetto scelto per l’installazione.

## Ambienti

Con Python 3.14.11 la matrice comprende Core 2026.10.4 con aiomelcloudhome
0.3.0 e Core 2026.12.3 con 0.3.3. Solo queste due coppie sono usate per la
convivenza con le piattaforme ufficiali. Ogni Core esegue anche la suite
separata con il client 0.3.1. Non forzare 0.3.1 sul Core 2026.12.3.
Le librerie sono preinstallate nel banco di prova.

## Come ripetere i controlli

Usare una copia pulita del commit in un ambiente isolato per ogni coppia.
Conservare separatamente i due ZIP HACS delle versioni di partenza e
confrontarne i digest con i rispettivi `SHA256SUMS`.

```bash
ruff check custom_components tests tools
python -m pytest -q
python tools/build_release.py
```

Per ciascuna coppia ufficiale eseguire anche i due percorsi seguenti.
I percorsi di esempio puntano a copie locali degli ZIP già verificati.

```bash
python tools/check_upgrade.py ../pacchetti/0.5.1/melcloud_diagnostics.zip dist/melcloud_diagnostics.zip --official
python tools/check_upgrade.py ../pacchetti/0.9.0/melcloud_diagnostics.zip dist/melcloud_diagnostics.zip --official
```

Il banco carica le integrazioni in nuove istanze del Core con risposte simulate.
A ogni passaggio usa un processo distinto. La prova parte sia da zero sia da
un account sintetico già configurato. La rimozione avviene solo nella copia
temporanea. Il ripristino usa la versione di partenza e la copia coerente
di `.storage`. Non equivale a ripristinare un backup completo di HA OS.

## Casi da controllare

| Prova | Evidenza locale |
|---|---|
| T01 | Totali o ore coerenti, zero e assenza distinti. Il rapporto 31,38 / 19,08 si visualizza come 1,64. |
| T02 | Giorni da 23 e 25 ore, duplicati e limiti della mezzanotte locale. |
| T03 | Rettifiche, riavvio, tariffe per data e ricalcolo senza accumulo. |
| T04 | Ore miste, antilegionella e lacune nel residuo. Verifica separata dei bilanci elettrico e termico. |
| T05 | Errori di rete e HTTP, pause, recupero e conservazione dei guasti. |
| T06 | Due pompe, assenza cloud, sensore locale perso e ripristinato, pausa, riavvio, cambio di unità e scaricamento. |
| T07 | Scritture interrotte, archivio illeggibile e ripristino su copia. |
| T08 | Filtri dei rapporti, messaggi, inventario degli archivi e schermate sintetiche. |
| R1–R2 | Matrice, identità delle versioni HA e Python, due ZIP riproducibili e checksum. |
| R3 | Solo simulatore GitHub in memoria. Bozza, asset, prerelease, controlli sul commit e rifiuto di digest errati. Nessun caricamento reale. |
| R4–R5 | Avvio pulito, aggiornamenti diretti e ritorno alle versioni precedenti con backup. Controlli su ID rinominati, permessi, plance, guasti e Collaudo. |

Per la prova visiva si usano il frontend 20261125.7 in Edge e risposte
WebSocket sintetiche. Le quattro viste vengono aperte con cloud disponibile e
interrotto, italiano e inglese, temi chiaro e scuro, desktop e telefono emulato.
Nella vista Assistenza si cambia l’associazione del Collaudo mantenendo aperta
la stessa pagina. La sezione della sessione deve scomparire e riapparire.

## Limiti per la stabile

La simulazione non copre il download da HACS e la risoluzione delle dipendenze
su [HA OS e Supervisor](REQUISITI_E_COMPATIBILITA.md), un telefono fisico, i
sensori ESPHome reali, l’app Mitsubishi o l’attendibilità fisica dei kWh.
L’adattatore locale resta sperimentale e disattivato. Per la stabile servono
una giornata conclusa con riscaldamento e ACS e sette giorni consecutivi della
stessa candidata su impianto autorizzato. Confrontare unità, giorno, fuso e
istante di aggiornamento. Registrare le situazioni mai osservate senza indurle.
Vedi la [procedura di ripristino](AGGIORNAMENTI.md).
