# Confrontare due sensori locali con MELCloud Home

L’adattatore sperimentale è disattivato all’installazione. Usa soltanto stati
già presenti in Home Assistant. Il componente non interroga il bus, non installa
firmware e non invia comandi a ESPHome o alla pompa. Il contratto è stato
provato con dati sintetici. La sola presenza di Asgard, di un controller FTC
o di due contatori non garantisce che i dati richiesti siano disponibili.

## Attivazione e ripristino

In **Configura → Fonti locali sperimentali** scegli una pompa e un servizio.
Associa due sensori distinti e abilita la coppia solo dopo aver verificato
gli attributi qui sotto. Una coppia vale per un solo servizio della pompa.
Non riutilizzare i sensori per altre unità. Se cambia l’ID di un sensore
ricontrolla l’associazione. Per tornare al solo cloud riapri la stessa scelta
e disattiva la coppia. La voce configurata, i permessi, il registro dei guasti
e lo storico dei report Mitsubishi vengono conservati.

Per impostazione iniziale la coppia cloud valida ha la precedenza.
**Preferisci la coppia locale** inverte la priorità. Indica se il report cloud
comprende gli ausiliari solo quando ne conosci il perimetro. Seleziona
**Ignoto** in caso di dubbio. Il componente può presentare due coppie senza
dedurre una discordanza. Non sommare questi dati al consumo della pompa.

## Contratto di ingresso

Servono due entità del dominio `sensor`. Lo stato è un numero finito e non
negativo in kWh. Ogni sensore riporta l’incremento della giornata locale
precedente, da mezzanotte inclusa alla mezzanotte successiva esclusa.
Il fuso è quello di Home Assistant, inclusi i giorni di 23 o 25 ore.
Non usare una potenza istantanea, un registro cumulativo o un valore giornaliero
ancora in corso. L’adattatore non sottrae contatori e non stima le ore mancanti.

| Attributo dello stato HA | Valore atteso |
| --- | --- |
| `unit_of_measurement` | `kWh` |
| `source` | `esphome` |
| `source_instance` | Stringa non vuota identica per i due sensori, massimo 128 caratteri. Usare un alias locale. |
| `unit_id` | Facoltativo. Se presente deve corrispondere all’unità selezionata. |
| `service` | `total`, `heating` o `dhw`, secondo l’associazione |
| `direction` | `consumed` per l’elettricità, `produced` per il calore |
| `period_start`, `period_end` | Estremi ISO 8601 con offset o Z, equivalenti alle due mezzanotti locali |
| `origin_at` | Istante ISO con fuso, dalla fine del periodo fino all’acquisizione HA inclusa |
| `point` | `unit` oppure `compressor`, identico per i due sensori |
| `auxiliaries` | Booleano. Vero se inclusi, falso se esclusi. Con `compressor` deve essere falso. |
| `energy_kind` | `measured` o `estimated`, dichiarato separatamente per ciascuna direzione |
| `interval_type` | `increment`. Una classe di stato `total_increasing` viene respinta. |
| `reset` | Booleano falso. Un azzeramento che invalida il periodo impedisce di usare la coppia. |
| `uncertainty_kwh` | Facoltativo, limite assoluto finito e non negativo in kWh |

Il tempo di acquisizione è `last_updated` dello stato HA. Non sostituisce
`origin_at`. La validazione è strutturale e non certifica la precisione degli
strumenti. Una lettura oltre 36 ore, fuori periodo, priva di metadati obbligatori
oppure incoerente rende inutilizzabile la coppia locale.

### Esempio sintetico

Per il 25 ottobre 2026 in Europe/Rome, il primo estremo è
`2026-10-25T00:00:00+02:00` e l’ultimo `2026-10-26T00:00:00+01:00`.
Se entrambi gli incrementi coprono queste 25 ore, 6 kWh elettrici e 24 kWh
termici danno COP 4,00. Una coppia cloud di 10 e 32 kWh dà 3,20.
Con priorità cloud il risultato passa da 3,20 a 4,00 quando il cloud si
interrompe. Se manca poi il contatore termico locale il COP diventa
sconosciuto. La rettifica locale a 18 kWh termici ripristina COP 3,00.
Al ritorno della coppia cloud valida riappare 3,20.

## Come leggere il sensore

La chiave `selected_cop_<servizio>` identifica un sensore distinto dai
report originari. Per ottenere un COP occorrono sempre due letture della
stessa fonte per lo stesso servizio. Zero elettrico e zero termico restano
valori disponibili con COP sconosciuto. Una produzione positiva senza
consumo rende la coppia incoerente. Un COP cloud stimato su una parte delle
ore non può sostituire una giornata intera.

- `source` e `reason` spiegano la scelta. `fallback_local` e `fallback_cloud`
  indicano l’uso della seconda fonte. `unavailable` indica che mancano
  entrambe le coppie valide. Durante il Collaudo la valutazione è sospesa.
- `local` e `cloud` distinguono kWh, natura della lettura e tempi disponibili.
  `local_reason`, `cloud_reason` e `direction_issues` spiegano gli scarti.
- `conflict` segnala una differenza numerica esatta solo se periodo, punto di
  misura e ausiliari coincidono. Un valore nullo rimanda a `comparison_reason`.
  La differenza da sola non è prova di guasto o errore di misura.
- Gli aggiornamenti dei due sensori e il cambio del giorno funzionano anche
  in assenza del cloud. L’adattatore conserva in memoria fino a 90 cambi
  per unità e servizio. Lo storico dopo un riavvio dipende dal Recorder di
  Home Assistant e dalla sua configurazione. Il dettaglio delle due coppie
  non viene registrato dal sensore. La fonte scelta resta tra gli attributi.
