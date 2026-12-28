# Energia Ecodan 0.5.0

Il componente legge il report giornaliero MELCloud Home sulle unità aria-acqua già
selezionate. Non richiede una nuova integrazione, un contatore o un secondo accesso.
Usa lo stesso account e la sessione del componente installato.

## Cosa si vede

Sul dispositivo compaiono energia elettrica assorbita ed energia termica prodotta
in kWh, COP di oggi e di ieri e stato del report. Il COP è il rapporto tra energia
termica e assorbimento nello stesso giorno. Resta sconosciuto se manca uno dei
valori o se il consumo è zero. Il giorno corrente è parziale. Gli attributi
`consumption_type` e `production_type` distinguono stime (`estimated`), misure
dichiarate (`measured`) e origine incerta (`unspecified`). Anche il COP ricavato
da una stima è indicativo. Nessuna misura di potenza istantanea.

Il servizio interroga separatamente oggi e ieri al massimo ogni 30 minuti, a partire
dal caricamento, nel fuso di Home Assistant. Impostare lo stesso fuso dell'impianto.
Gli intervalli sono delimitati da due mezzanotti locali anche nei giorni di 23 o 25 ore.
Un report assente non viene sostituito con zeri. Il valore di ieri può assestarsi
dopo mezzanotte. La lettura si sospende durante il collaudo diagnostico.
Le letture in memoria vengono richieste nuovamente al riavvio.

Per la plancia Energia usare il solo consumo elettrico di oggi come dispositivo
individuale. Non aggiungerlo al prelievo dalla rete già misurato dal contatore.
Le statistiche partono dalla prima lettura e possono perdere rettifiche tardive
o l'ultimo intervallo della giornata. Per verificare un giorno completo confrontare
il dato di ieri con l'app. Il costo e i totali mensili dipendono da tariffe e storico
configurati in Home Assistant. Il componente non presume prezzi o fasce orarie.

## Installazione e sicurezza

Salvare una copia della versione installata. Sostituire la sola cartella
`custom_components/melcloud_diagnostics` con quella del pacchetto completo,
verificare la configurazione e riavviare Core. Non eliminare la voce configurata.
Per tornare alla 0.4.1 ripristinare la cartella precedente e riavviare Core.
Non occorre migrare i dati diagnostici. Le opzioni di comando restano invariate.

I report usano un GET su percorso fisso con redirect disabilitati. Il servizio
Mitsubishi richiede Internet e può cambiare senza preavviso. I parametri della
richiesta, gli identificatori e la risposta grezza non sono scritti nei log del
componente. L'account resta nella voce di configurazione di Home Assistant.
Proteggere accesso amministrativo e backup. Evitare di condividere esportazioni
contenenti valori operativi o log di rete completi.
