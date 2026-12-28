# Mandata e ritorno su Ecodan

La versione 0.5.1 aggiunge due sensori in °C alle unità aria-acqua già configurate. Legge il report delle temperature interne ogni dieci minuti. Usa le serie generali e ignora quelle di zona. L'account e il fuso orario configurati devono corrispondere all'impianto.

- `sampled_at` riporta l'ora effettiva del dato in UTC. Le due serie possono essere asincrone. Evitare di sottrarre letture lontane nel tempo.
- `recent_c` contiene coppie [secondi Unix, °C] in memoria, al massimo un campione ogni dieci minuti nelle ultime 24 ore. Recorder conserva lo stato e l'orario, escludendo questa serie. Dopo un riavvio la prima richiesta copre otto ore e il servizio può estendere la finestra.
- Vengono scartati i punti all'ora esatta, potenzialmente interpolati, la ripetizione finale del report, le ore locali ambigue e i campioni futuri. Una lettura autentica all'ora esatta può quindi mancare.
- `report_error` segnala un errore dell'ultima lettura. Il valore scade dopo 90 minuti. Un'unità priva delle serie mostra valori sconosciuti. Lo storico non viene ricostruito artificialmente.

Prima dell'installazione salvare la cartella dell'integrazione. Per tornare alla versione precedente ripristinare l'intera cartella salvata e riavviare Core. Nessuna nuova credenziale o modifica ai comandi.
