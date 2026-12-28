# Aggiornamenti senza riconfigurare l’impianto

## Prerelease 1.0.0-rc.4

La RC4 conserva nell’archivio anche i giorni con ore di calore prive di consumo
e mostra i limiti del COP. Comprende la diagnostica nativa per singolo
dispositivo della RC3, rimasta locale, descritta nella [guida utente](GUIDA_UTENTE.md).
La RC1 è stata scartata per un errore al salvataggio del Collaudo.

Le versioni fino alla RC3 non leggono un archivio energia che contiene un
giorno concluso con quelle ore. Lo storico energetico risulta in errore. Per
tornare indietro ripristina insieme il componente e il backup di `.storage`
dello stesso momento.

### Ricevere la prerelease tramite HACS

1. Conserva un backup verificato e lo ZIP della versione installata.
2. In **Impostazioni → Dispositivi e servizi → Entità** cerca MELCloud
   Diagnostics fra le entità di HACS. Includi anche le entità disabilitate.
3. Abilita l’[interruttore delle prerelease](https://hacs.dev/docs/use/entities/switch/)
   di questo repository, poi accendilo. Al controllo successivo HACS
   includerà le versioni beta. Lasciandolo spento continuerai a ricevere
   solo le versioni stabili.
4. Verifica che l’aggiornamento proposto sia **v1.0.0-rc.4**. Dopo
   l’installazione riavvia Home Assistant. Conserva la voce configurata.
   Controlla unità, permessi, plance, letture e storico.

### Prova manuale dello ZIP e ripristino

1. Prima di intervenire sull’istanza di prova, conserva lo ZIP della versione
   installata e un backup verificato di Home Assistant che includa configurazione,
   registro delle entità, plance, Recorder, storico dei guasti, archivio energia e
   Collaudo. I backup possono contenere segreti. Tienili fuori dal repository.
2. Controlla il digest del pacchetto confrontandolo con la relativa riga di
   `SHA256SUMS`. Lo ZIP completo contiene la cartella
   `custom_components/melcloud_diagnostics`. Lo ZIP destinato a HACS contiene
   direttamente il suo contenuto. Non annidare due copie del componente.
3. Ad HA fermo sostituisci solo la cartella del componente personalizzato con
   quella della versione scelta. Preserva la voce configurata e i dati in
   `.storage`. Non sovrapporre i file a quelli di una versione diversa.
4. Riavvia e verifica versione, unità, permessi, ID rinominati, letture,
   storico, plance e ultimo Collaudo. Controlla che l’app Mitsubishi sia ancora
   utilizzabile. Non provocare guasti o variazioni per fare la prova.
5. Se il problema riguarda solo i sensori opzionali, disattiva la coppia in
   **Configura → Fonti locali sperimentali**. Per un ritorno completo, usa ad
   HA fermo la versione precedente e il backup coerente dello stesso momento.
   Riavvia e ripeti i controlli. Il ripristino riporta i dati alla data del
   backup. Prima conserva separatamente eventuali dati successivi da recuperare.

Le prove automatiche partono dalla 0.5.1 e dalla 0.9.0. Per ciascuna installano
gli ZIP in directory temporanee e ripristinano insieme codice e dati precedenti.
La retrocompatibilità di una vecchia versione con archivi modificati dalla
candidata non è stata provata. Una plancia creata dopo il backup può richiedere
entità assenti nella versione precedente.

### Cambiamenti osservabili

| Versione | Novità | Cosa verificare dopo il riavvio |
|---|---|---|
| 0.5.2 | COP senza doppio arrotondamento, ore coerenti | Automazioni che confrontano valori numerici esatti o incontrano dati mancanti |
| 0.6.0 | Riscaldamento, ACS, residui, temperature e ΔT | Copertura e sincronizzazione dei campioni |
| 0.7.0 | Archivio locale e tariffe facoltative | Primo dato disponibile, giorni completi e valute |
| 0.8.0 | Regole e riepilogo su consenso | Notifiche inizialmente disattivate, nessun allarme tecnico dedotto |
| 0.9.0 | Fonti locali sperimentali | Associazioni esplicite, nessun riuso di sensori tra unità o account |
| 1.0.0-rc.2 | Quattro viste native, rapporto ordinario filtrato e riconoscimento del formato RC | Plance esistenti invariate, salvataggio e visibilità del Collaudo per unità |
| 1.0.0-rc.3 | Diagnostica nativa separata per singolo dispositivo, inventario anonimo delle serie già ricevute | Lettura monitor ATW solo su richiesta, campi candidati da verificare, vecchi Collaudi invariati |
| 1.0.0-rc.4 | Giorni a basso carico in archivio, limiti del COP per campioni in kW interi | COP mensile con più giorni, attributi `cop_min` e `cop_max`, ritorno solo con il backup coerente |

La stabile è rinviata. Vedi [compatibilità e limiti delle prove](REQUISITI_E_COMPATIBILITA.md).

## Versioni precedenti

### Release 0.4.1 e 0.4.0

Per il passaggio alla 0.4.1 usare la [guida 0.4.1](RELEASE_041.md). HACS può
rilevare la release ordinaria ai propri controlli periodici; se non compare,
aggiornare le informazioni o scegliere Scarica di nuovo → v0.4.1. Riavvio HA
richiesto, senza eliminare account o configurazioni. Schema 1 e journal invariati;
la 0.4.0 resta disponibile e un downgrade torna anche alle vecchie interpretazioni.

Le istruzioni seguenti descrivono la release 0.4.0.

Seguire la [guida 0.4.0](RELEASE_040.md), con [requisiti e compatibilità](REQUISITI_E_COMPATIBILITA.md).
Aggiornare da HACS e riavviare HA, senza cancellare o ricreare configurazioni.
Config entry 1.1, ID e journal storage 1 restano compatibili con la 0.3.0;
il Collaudo usa storage separato. Le dashboard non sono sovrascritte.
La 0.3.0 resta disponibile per il ripristino; downgrade su impianto reale non
collaudato, conservare backup coerente. La CI registra la versione HA risolta
per ciascun job: pinned/latest uguali non costituiscono due versioni verificate.

### Release 0.3.0

Seguire la [guida 0.3.0](RELEASE_030.md) per aggiornare dal normale canale
HACS. Tag v0.3.0, manifest/costante/Python 0.3.0. Riavvio HA richiesto,
nessuna modifica sulla pompa.
Config entry 1.1 e storage 1 compatibili con 0.2.1, senza reset o migrazione
distruttiva. Fare backup prima dell'aggiornamento. Per tornare indietro scegliere
v0.2.1 in HACS e riavviare, preservando account e registro.

La pubblicazione ordinaria rende la 0.3.0 latest. ZIP HACS esatto:
`melcloud_diagnostics.zip`. Il workflow verifica entrambe le versioni HA previste,
crea una bozza, carica gli asset e ne controlla dimensioni e digest prima di renderla
pubblica con prerelease=false. Una bozza incompleta non va pubblicata manualmente.

## Come arriva un aggiornamento

Quando viene pubblicata una nuova **release GitHub**, HACS può rilevarla e
mostra un aggiornamento disponibile per MELCloud Diagnostics. Il changelog
è nel dettaglio dell’aggiornamento e nella pagina della release. Un semplice
commit su main non costituisce una nuova versione per gli utenti.

La rilevazione non è istantanea: dipende dai controlli periodici di HACS.
Puoi usare **Aggiorna informazioni** nel menu della repository per anticiparla.
Questo è l’avviso nel sistema di aggiornamenti HA/HACS; una notifica push sul
telefono richiede una tua automazione e non viene attivata automaticamente.

## Procedura consigliata

1. Leggi il changelog, inclusi versione HA richiesta, migrazioni e riavvio.
2. Esegui il normale backup HA prima di aggiornare.
3. Aggiorna **l’integrazione esistente** da HACS.
4. Riavvia HA quando richiesto. Le modifiche al codice Python richiedono il
   riavvio per essere caricate; non viene riavviato automaticamente l’impianto.
5. Verifica il ritorno delle letture. Non eliminare né ricreare l’account.

## Cosa viene conservato

Il dominio `melcloud_diagnostics`, gli identificativi univoci delle entità e
il registro `.storage/melcloud_diagnostics.<entry_id>` sono contratti stabili.
La configurazione account, la selezione delle pompe e i permessi già salvati
restano nella config entry HA. Gli aggiornamenti non scrivono impostazioni
sulla pompa e non sovrascrivono le plance.

Le proposte di comando non ancora concluse vengono invalidate dal riavvio:
non vengono riprese o inviate in seguito. La cronologia FTC non viene cancellata.
Il registro locale non viene mai inserito nella cartella dell’integrazione,
che HACS sostituisce durante un aggiornamento.

Questo riduce i rischi di regressione, ma non garantisce che ogni futura
release sia priva di problemi. I cambi incompatibili devono avere migrazioni,
test e istruzioni esplicite. Non rinominare gli ID per correggere un semplice
nome visualizzato. Un cambiamento del formato di storage richiede una
migrazione separata, non la cancellazione del file esistente.

## Processo per chi rilascia

1. Modificare codice e test; verificare config entry precedenti, storico e ID.
2. Aggiornare la versione in `manifest.json` e `pyproject.toml`.
3. Aggiungere in `CHANGELOG.md` una sezione `## [versione] - data` con novità,
   effetti sui dati, compatibilità, eventuali azioni richieste e riavvio.
4. Attendere i test del branch main, inclusa la matrice sull’ultima HA stabile.
5. Creare e inviare un tag `vVERSIONE` corrispondente ai due manifest.
6. Il workflow Release riesegue i test, costruisce i pacchetti e pubblica
   release, changelog e checksum. Se i test falliscono, la release non viene pubblicata.
7. HACS usa il pacchetto `melcloud_diagnostics.zip` e la versione minima HA
   dichiarata in `hacs.json`. Non ripubblicare lo stesso tag con codice diverso.

Il workflow settimanale sull’ultima stabile segnala incompatibilità nuove:
non aggiorna i sistemi degli utenti e non pubblica una release da solo.

## Tornare alla versione precedente

Leggi prima le note della versione: una migrazione futura potrebbe non essere
reversibile. Se non ci sono cambi di schema, HACS permette di riscaricare una
versione precedente. Riavvia poi HA. In caso di dubbi usa un backup coerente
con quella versione, preservando sia configurazione sia registro.

La prima pubblicazione 0.2.0 mantiene schema e ID del prototipo 0.1.0.

## Checkpoint locali precedenti (storico)

I paragrafi seguenti documentano le build locali precedenti al versionamento
della 0.3.0. Per installare la versione corrente usare la guida sopra.

Questo incremento mantiene config entry 1.1, storage 1, versione pacchetto 0.2.1,
dominio, identificativi e dashboard. Nessuna migrazione o riconfigurazione è
necessaria. La vista normalizzata si ricostruisce al poll successivo; lo storico
precedente viene letto come prima. Il registro ignora valori nulli nelle variazioni.

Prima di un eventuale collaudo autorizzato, salvare un backup HA coerente che
comprenda configurazione e `.storage/melcloud_diagnostics.<entry_id>`. Il rollback
del codice alla 0.2.1 non richiede conversione del registro; ripristinare il backup
solo se occorre recuperare anche lo stato precedente. Non eliminare config entry
o registro e non ripristinare impostazioni sulla pompa. Questa sessione non esegue
installazioni, ripristini o prove sull'impianto reale.

Per una verifica locale dei pacchetti senza sostituire quelli già in `dist`:

```powershell
.venv/Scripts/python.exe tools/build_release.py --output-dir dist/validation-ftc-foundation
```

Il pacchetto ottenuto è soltanto un artefatto di verifica, con versione ancora
0.2.1: non caricarlo su GitHub né sostituire gli asset della release pubblicata.

## Consolidamento persistenza e ripristino

Il consolidamento aggiunge soltanto campi opzionali allo storage 1; i test
leggono registri precedenti e verificano che Store HA 1 legga ancora quelli nuovi.
Non occorre ricreare account o entità. File corrotti, futuri/non riconosciuti e
file scomparsi durante l'esecuzione bloccano il salvataggio invece di essere
azzerati. Non modificarli manualmente per aggirare il controllo.

In caso di errore: conserva il report e una copia protetta del registro; interrompi
l'istanza HA di prova, verifica spazio/permessi e ripristina un backup coerente
di configurazione e storage. Riavvia e confronta guasti e ID. Ripristinare una
versione precedente del codice non richiede conversione dei campi aggiuntivi;
un ripristino del backup riporta anche la storia al momento del backup.
Se il file manca già al primo caricamento, il software non può distinguere una
prima installazione da una cancellazione precedente: serve il confronto con il
backup. Nessun ripristino dell'impianto è necessario.

Per il pacchetto di questo secondo ciclo usa una destinazione distinta:

```powershell
.venv/Scripts/python.exe tools/build_release.py --output-dir dist/validation-reliability
```

Versione ancora 0.2.1, artefatto non rilasciato; i pacchetti precedenti restano
intatti. Installazione reale e collaudo seguono la
[procedura dedicata](COLLAUDO_MELCLOUD_HOME.md), solo dopo autorizzazione.
