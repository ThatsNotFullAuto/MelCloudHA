# Entità esposte

La 1.0.0-rc.4 è una prerelease. La diagnostica nativa per dispositivo
descritta sotto non aggiunge entità.

Le tabelle riportano le 97 chiavi stabili di MELCloud Diagnostics. Home Assistant assegna gli `entity_id`, che possono essere personalizzati. Per le entità di ogni pompa, incluso `test_for_unit`, il `unique_id` combina l’identificatore cloud dell’unità e la chiave, separati da un trattino basso. I sensori di sessione e il pulsante del Collaudo usano invece l’ID della voce di configurazione.

L’ACS è l’acqua calda sanitaria. Il COP è il rapporto tra energia termica prodotta ed energia elettrica assorbita, senza unità. Con consumo nullo o una delle due energie mancanti il COP è sconosciuto. Le date dei report e dei periodi seguono il fuso orario di Home Assistant.

## Convenzioni di stato

- `unknown` indica un valore sconosciuto. Un dato mancante, un numero non valido o un valore fuori dall’elenco ammesso può produrre questo stato. Il componente distingue un valore mancante da uno zero misurato.
- `unavailable` indica un’entità indisponibile. I sensori ordinari e binari richiedono un aggiornamento riuscito dell’unità. Archivio, regole e COP selezionati restano disponibili finché l’unità è presente nei dati del coordinatore, anche dopo un errore cloud.
- Alcuni sensori espongono `unknown`, `unavailable` o `unsupported` come esiti della fonte o della funzione. Per distinguere i casi, consultare anche gli attributi. `unsupported` indica una funzione non supportata.
- Gli attributi possono mancare prima della prima osservazione. Per i calcoli nei template controllare lo stato con `has_value()` e la presenza dei singoli attributi.

## Sensori di stato e diagnosi per unità

Questi sensori e i sensori binari espongono `source` (fonte), `observed_at` (istante di acquisizione) e `history_status` (accesso allo storico errori). L’acquisizione indica quando il componente ha ricevuto i dati. Le tre entità della Zona 2 vengono create solo quando compare il campo `OperationModeZone2`.

| Chiave | Nome | Unità / valori | Attributi e limiti |
|---|---|---|---|
| `error_code` | Codice errore | campo `ErrorCode`, sconosciuto se assente | Codice riportato così come ricevuto. |
| `operation_mode` | Stato operativo | valori ammessi `Unknown`, `Stop`, `HotWater`, `Heating`, `Cooling`, `FreezeStat`, `LegionellaPrevention`, `Heat`, `HeatZones`, `Cool` | `Unknown` è un valore dichiarato dal cloud. Un valore fuori elenco dà stato sconosciuto. |
| `zone1_mode`, `zone2_mode` | Zona 1/2 · metodo regolazione | valori ammessi `HeatRoomTemperature`, `HeatFlowTemperature`, `HeatCurve`, `CoolRoomTemperature`, `CoolFlowTemperature`, `DryFloor` | Modalità dichiarata dal cloud. Sconosciuta se assente o fuori elenco. |
| `last_error` | Ultimo errore registrato | codice, sconosciuto se il registro è vuoto | Ultimo evento nel registro locale, anche se già cessato. |
| `last_error_reason` | Descrizione ultimo errore | testo fino a 255 caratteri, sconosciuto se il registro è vuoto | Descrizione associata all’ultimo errore. |
| `p1_30d` | P1 conosciuti negli ultimi 30 giorni | conteggio o sconosciuto | Errori P1 iniziati nelle ultime 30 × 24 ore nel registro locale. Sconosciuto finché lo storico non è inizializzato. |
| `history_status` | Disponibilità storico errori | `available`, `unavailable`, `unsupported`, `unknown` | `unknown` precede il primo esito di accesso allo storico. |
| `ftc_model` | Modello FTC dichiarato | testo o sconosciuto | Modello dichiarato dal cloud, sconosciuto se assente. |
| `TankWaterTemperature`, `SetTankWaterTemperature` | Temperatura ACS / setpoint ACS | °C | Ciascun valore è sconosciuto se manca o non è un numero finito. |
| `RoomTemperatureZone1`, `SetTemperatureZone1` | Temperatura ambiente Zona 1 / setpoint Zona 1 | °C | Sconosciuti se il cloud omette il campo o il valore non è numerico e finito. |
| `RoomTemperatureZone2`, `SetTemperatureZone2` | Temperatura ambiente Zona 2 / setpoint Zona 2 | °C | Stesse condizioni della Zona 1, con `OperationModeZone2` presente. |
| `rssi` | Segnale Wi-Fi | dBm | Sconosciuto se assente o non numerico. |
| `last_update` | Ultima acquisizione cloud | timestamp | Ora di acquisizione dei dati dell’unità. |
| `last_error_at` | Data ultimo errore | timestamp | Inizio registrato dell’ultimo errore, sconosciuto se il registro è vuoto. |
| `last_error_cleared` | Data cessazione ultimo errore | timestamp | Sconosciuta se manca un errore o la sua data di cessazione. |

## Energia giornaliera

I suffissi `_0` e `_1` indicano oggi e ieri. I report vengono richiesti ogni 30 minuti circa, con pausa durante il Collaudo. Per i valori giornalieri, incluse la ripartizione per servizio e la temperatura esterna, serve un report acquisito oggi da non più di 75 minuti. Un report assente o scaduto rende sconosciuti i valori numerici. Lo stato della ripartizione diventa `unavailable`.

| Chiave | Significato | Unità | Valore sconosciuto o limite |
|---|---|---|---|
| `report_consumed_0`, `report_consumed_1` | Energia elettrica assorbita oggi / ieri | kWh | Sconosciuta se manca il consumo. Il conteggio di oggi parte dalla mezzanotte locale. |
| `report_produced_0`, `report_produced_1` | Energia termica prodotta oggi / ieri | kWh | Sconosciuta se manca la produzione. Il conteggio di oggi parte dalla mezzanotte locale. |
| `report_cop_0`, `report_cop_1` | COP giornaliero oggi / ieri | senza unità | Manca una coppia coerente, il consumo è zero o il rapporto non è finito. |
| `energy_report_status` | Esito dell’aggiornamento dei report | stato | Sconosciuto prima del primo esito. Per oggi indica il tipo di consumo dichiarato. Gli altri esiti sono `yesterday_only`, `no_data`, `unsupported`, `timezone_mismatch`, `unavailable`. |

Tutte queste entità espongono `source` (`melcloud_home`), `time_zone_source` (`unit` o `home_assistant`), `consumption_type` e `production_type` (`measured`, `estimated` o `unspecified`). `last_report` indica l’ultima acquisizione per il giorno richiesto, oppure per l’unità nel sensore di stato.

I sensori giornalieri aggiungono `period` (`partial` per oggi, `revisable` per ieri), `quality` (`complete`, `partial`, `anomalous` o `unavailable`) e `reason`, per esempio `stale_report` o `missing_report`. Con un report valido compaiono anche `report_date`, `method` (`totals`, `hourly` o `unpaired`), `expected_hours`, `consumed_hours`, `produced_hours` e `paired_hours`. Con totali validi, le sole ore non coincidenti danno `quality` `partial` e `reason` `unaligned_hours`. I sensori COP aggiungono `cop_min` e `cop_max` solo quando le ore mostrano campioni in kW interi. Sono i limiti del solo troncamento, non dell’accuratezza della stima. Per i totali di oggi Home Assistant espone anche `last_reset` quando il report è valido.

## Temperature da report

| Chiave | Significato | Unità | Valore sconosciuto o limite |
|---|---|---|---|
| `flow_temperature` | Ultima temperatura di mandata | °C | Manca un campione valido, è futuro o risale a oltre 90 minuti prima. |
| `return_temperature` | Ultima temperatura di ritorno | °C | Stesse condizioni della mandata. La serie ha orari propri. |
| `water_delta_t` | Mandata meno ritorno | K | Una temperatura è sconosciuta, gli ultimi campioni distano oltre 5 minuti o la lettura del report acqua è fallita. |
| `outside_temperature_0`, `outside_temperature_1` | Ultima temperatura esterna oggi / ieri | °C | Manca un report giornaliero utilizzabile o un campione valido del giorno. I punti futuri sono esclusi. |

Il report acqua viene aggiornato ogni 10 minuti circa, con pausa durante il Collaudo. Per mandata e ritorno `sampled_at` indica l’ora del campione, `recent_c` contiene le coppie di timestamp Unix in secondi e temperatura in °C, `report_error` segnala una lettura fallita. Un campione recente può restare visibile dopo un errore. Il ΔT usa solo gli ultimi due campioni, senza interpolazione. Espone `source`, `report_error`, `flow_temperature_at` e `return_temperature_at` quando disponibili. Se il ΔT è sconosciuto, `reason` indica `unavailable` o `incomparable_temperatures`.

Per la temperatura esterna si applicano gli attributi giornalieri della ripartizione descritti sotto. Con campioni disponibili si aggiungono `sampled_at` e `recent_c`. Se il report è valido ma manca la serie, `reason` vale `missing_outside`. Il Recorder esclude `recent_c` per tutte le temperature.

## Ripartizione giornaliera tra servizi

Il componente stima l’energia di riscaldamento e ACS usando ore complete con una coppia di kWh e un solo servizio attivo identificabile. Una quota di standby può rientrare nell’ora attribuita. Le ore miste, quelle con dati insufficienti e gli altri modi operativi restano nel residuo. L’ora in corso resta fuori dalla stima.

| Chiave | Significato | Unità | Valore sconosciuto o limite |
|---|---|---|---|
| `service_heating_consumed_0`, `service_heating_consumed_1` | Assorbimento riscaldamento oggi / ieri | kWh | Manca una coppia attribuibile al riscaldamento. |
| `service_heating_produced_0`, `service_heating_produced_1` | Produzione riscaldamento oggi / ieri | kWh | Manca una coppia attribuibile al riscaldamento. |
| `service_heating_cop_0`, `service_heating_cop_1` | COP riscaldamento oggi / ieri | senza unità | Mancano le energie attribuite o il consumo è zero. |
| `service_dhw_consumed_0`, `service_dhw_consumed_1` | Assorbimento ACS oggi / ieri | kWh | Manca una coppia attribuibile all’ACS. |
| `service_dhw_produced_0`, `service_dhw_produced_1` | Produzione ACS oggi / ieri | kWh | Manca una coppia attribuibile all’ACS. |
| `service_dhw_cop_0`, `service_dhw_cop_1` | COP ACS oggi / ieri | senza unità | Mancano le energie attribuite o il consumo è zero. |
| `service_residual_consumed_0`, `service_residual_consumed_1` | Assorbimento residuo oggi / ieri | kWh | Manca il consumo totale. Se nulla è attribuibile, il residuo coincide con il totale disponibile. |
| `service_residual_produced_0`, `service_residual_produced_1` | Produzione residua oggi / ieri | kWh | Manca la produzione totale. Se nulla è attribuibile, il residuo coincide con il totale disponibile. |
| `service_coverage_0`, `service_coverage_1` | Quota del consumo elettrico attribuita oggi / ieri | % | Consumo nullo o assente, oppure dati oltre i totali. Con consumo positivo e nessuna attribuzione può valere 0%. |
| `service_mixed_hours_0`, `service_mixed_hours_1` | Fasce orarie con più modi attivi oggi / ieri | conteggio di ore | Sconosciuto senza bilancio. Conta le fasce classificate `mixed`, anche se incomplete. |
| `service_status_0`, `service_status_1` | Stato della ripartizione oggi / ieri | stato | `unavailable` se manca il bilancio o entrambi i servizi sono indisponibili. `partial` se i metodi differiscono o la copertura è inferiore al 100% o ignota. Altrimenti `estimated` o `direct` secondo il metodo comune. |

Gli attributi giornalieri comuni a ripartizione e temperatura esterna sono `source`, `period`, `last_report`, `reason` e, con un report valido, `report_date`. Quando esiste il bilancio, i sensori della ripartizione aggiungono `coverage` in percentuale.

- Per riscaldamento e ACS, `method` indica stima oraria (`estimated`), coppia diretta (`direct`) o assenza di dati (`unavailable`). Gli altri attributi sono `hours`, `standby_included`, `consumption_type`, `production_type` e `reason` specifico del servizio.
- Lo stato della ripartizione espone `heating_method`, `dhw_method`, `expected_hours`, `unknown_hours`, `mixed_hours`, `inventory` e `timeline`. Quest’ultimo può essere disponibile anche con sole osservazioni delle modalità. Ogni fascia contiene `start`, `end`, `mode`, `seconds` coperti, `consumed`, `produced`, `standby_included`, `source` e `quality`. Il Recorder esclude `timeline` e `inventory`.

## Archivio e periodi

L’archivio locale può essere consultato anche durante un’interruzione del cloud. I periodi usano date locali inclusive. Ogni COP di periodo divide la somma dei kWh termici per la somma dei kWh elettrici sugli stessi giorni con coppie valide, anche parziali. Se mancano coppie utilizzabili il COP è sconosciuto. Le somme mensili di consumo e produzione includono separatamente i valori disponibili.

| Chiave | Significato | Unità | Valore sconosciuto o limite |
|---|---|---|---|
| `energy_archive` | Stato dell’archivio | stato | `empty` senza giorni, `storage_error` per errore di archiviazione, `stale` per aggiornamenti falliti, report non supportato, fuso incompatibile o ultimo giorno diverso da oggi o acquisito da oltre 75 minuti. Altrimenti `available`. |
| `period_7d` | COP degli ultimi 7 giorni | senza unità | Da sei giorni fa a oggi. |
| `period_30d` | COP degli ultimi 30 giorni | senza unità | Da 29 giorni fa a oggi. |
| `period_month` | COP del mese | senza unità | Dal primo del mese a oggi. |
| `period_year` | COP dell’anno | senza unità | Dal 1º gennaio a oggi. |
| `period_custom` | COP del periodo scelto | senza unità | Sconosciuto anche se mancano le date, sono invertite o la fine è futura. |
| `month_consumed` | Consumo elettrico del mese | kWh | Sconosciuto se manca ogni valore di consumo. |
| `month_produced` | Produzione termica del mese | kWh | Sconosciuta se manca ogni valore di produzione. |
| `month_coverage` | Giorni completi del mese | % | Giorni chiusi e completi sul totale atteso fino a oggi incluso. Può valere 0% con archivio vuoto. |
| `month_cost` | Costo variabile del mese | valuta della tariffa | Somma dei consumi valorizzati alla tariffa in vigore per ciascun giorno. Sconosciuto senza giorni valorizzabili o con valute diverse. |

Un errore di archiviazione o una configurazione dei periodi o delle tariffe non valida rende sconosciuti i riepiloghi. Gli attributi comuni sono `source`, `archive_status`, `last_acquisition` e `age_minutes` riferiti all’ultima data archiviata. `energy_archive` aggiunge `first_day` e `recovery`, stato del recupero manuale degli ultimi sette giorni chiusi (`idle`, `running`, `complete`, `partial`, `paused`, `busy`, `unsupported`, `unavailable` o `storage_error`).

Quando esiste un riepilogo, i sensori del periodo e del mese espongono anche questi attributi.

- `start`, `end`, `expected_days`, `available_days` (almeno un valore energetico), `complete_days`, `paired_days` (coppie valide per il COP), `coverage` in percentuale e `quality` (`complete`, `partial` o `unavailable`).
- `consumed`, `produced` e i soli kWh usati per il COP in `paired_consumed` e `paired_produced`.
- `cop_min` e `cop_max`, solo per i COP di periodo con campioni in kW interi e dettaglio orario di tutti i giorni abbinati. Il dettaglio dura 90 giorni.
- `heating_consumed`, `heating_produced`, `heating_cop`, `heating_method`, `dhw_consumed`, `dhw_produced`, `dhw_cop`, `dhw_method`. Ciascun servizio usa le proprie coppie giornaliere.
- `cost`, `currency`, `priced_days` e `cost_quality` (`complete`, `partial`, `unavailable` o `mixed_currency`). Un costo parziale copre solo i consumi con tariffa applicabile.

## COP selezionato per fonte

Questi sensori opzionali compaiono solo per le associazioni valide e univoche tra unità, servizio e coppia di sensori locali. Usano ieri e scelgono una coppia intera di energie da ESPHome o da MELCloud Home. Se la fonte preferita manca, possono usare l’altra. Il valore è sconosciuto durante il Collaudo, in attesa di dati, senza coppia valida o con consumo nullo.

| Chiave | Significato | Unità | Condizioni della coppia cloud |
|---|---|---|---|
| `selected_cop_total` | COP totale di ieri per fonte | senza unità | Giorno chiuso e completo, con energie coerenti. |
| `selected_cop_heating` | COP riscaldamento di ieri per fonte | senza unità | Come per il totale, con coppia di riscaldamento. Una stima richiede tutte le ore del giorno. |
| `selected_cop_dhw` | COP ACS di ieri per fonte | senza unità | Come per il totale, con coppia ACS. Una stima richiede tutte le ore del giorno. |

Il limite di età è 36 ore. Per la coppia locale servono letture incrementali in kWh sull’intera giornata, dalla stessa sorgente e con lo stesso punto di misura e perimetro degli ausiliari. I requisiti dei sensori sono descritti in [Fonti locali](FONTI_LOCALI.md).

- `day`, `service`, `start`, `end` descrivono il giorno e l’intervallo. `source` indica la fonte scelta (`esphome` o `melcloud_home`), `consumed` e `produced` i kWh scelti e `cop` il rapporto. `reason` spiega la scelta o l’indisponibilità. Prima della selezione compare solo `reason` con `paused` o `awaiting_data`.
- `local_reason`, `cloud_reason` e `direction_issues` spiegano i dati scartati. `conflict` indica una differenza numerica fra le coppie. È sconosciuto quando `comparison_reason` segnala una coppia mancante o perimetri ignoti o diversi.
- `local` e `cloud`, esclusi dal Recorder, descrivono le coppie disponibili con `source`, `point`, `auxiliaries`, `method`, `consumed` e `produced`. Per ogni energia sono presenti `kwh`, `kind`, `origin_at`, `acquired_at` e `uncertainty_kwh`. L’ora d’origine e l’incertezza possono essere sconosciute.

## Regole diagnostiche

Le regole producono indicazioni statistiche separate dal registro guasti. Lo stato è `alert` quando la condizione è soddisfatta, `clear` quando la verifica è riuscita senza segnalazioni e `suspended` quando mancano dati sufficienti o la valutazione è sospesa. Durante il Collaudo tutte le regole sono sospese. Prima della prima valutazione lo stato è sconosciuto.

| Chiave | Significato | Soglia predefinita | Quando la regola si sospende |
|---|---|---|---|
| `rule_cop_heating` | Calo del COP di riscaldamento | Ieri e l’altro ieri entrambi almeno 20% sotto la mediana di riferimento. | Dati energetici o condizioni non confrontabili, storico insufficiente o acquisizione interrotta. |
| `rule_cop_dhw` | Calo del COP ACS | Stessa soglia, su coppie ACS. | Stessi criteri applicati all’ACS. |
| `rule_dhw_cycles` | Variazione delle ricariche ACS fra l’altro ieri e ieri | Differenza di almeno 2 ricariche o variazione di almeno il 50% della durata mediana osservata. | ACS non supportata, intervallo incompleto, ciclo ambiguo o a cavallo della mezzanotte, oppure modalità antilegionella. |
| `rule_short_activity` | Attività brevi nell’ultima ora osservata | Almeno 4 episodi di riscaldamento, raffrescamento o ACS di al massimo 5 minuti, delimitati da cambi di modalità. | Ora non coperta per intero o acquisizione interrotta. Il numero di avvii del compressore resta ignoto. |
| `rule_data_gap` | Continuità dei dati | Lettura dell’unità più vecchia di 3 min o report supportato più vecchio di 75 min. Segnala anche errori, disconnessione o un report di ieri chiuso e incompleto. | In attesa della prima lettura o del primo report supportato, in assenza di altri problemi. |

Per il confronto dei COP servono due giorni chiusi e completi e almeno tre giorni di riferimento fra i 30 precedenti, esclusi i due in esame. Le giornate devono avere fonte e metodo coerenti, copertura elettrica di almeno l’80% e condizioni confrontabili. Le tolleranze sono 10 punti percentuali di copertura, 2 °C di temperatura esterna e 3 °C di mandata. Per le regole sulle attività, un intervallo superiore a 90 secondi tra letture interrompe la sequenza continua.

Ogni regola espone `rules_version`, `rule`, `state`, `reason`, `check`, `start`, `end` ed `evidence`. I dettagli disponibili in `evidence` dipendono dalla regola e dalla fase di valutazione.

- Per i COP, `baseline_cop`, `baseline_count`, `baseline_days`, `recent_cops`, `recent_coverage`, `coverage_pct`, `outside_c`, `flow_c`, `source`, `method`, `consumption_type`, `production_type` e `drop_pct`.
- Per ricariche e attività brevi, `coverage_pct`, `resolution_seconds`, `count` e `details_omitted`. Per le ricariche si aggiungono `count_delta`, `duration_pct`, `previous_count`, `cycles` e `median_seconds`. Ogni ciclo riporta `start`, `end`, `observed_seconds`, `tank_start_c` e `tank_last_c`. Per le attività brevi si aggiungono `short_minutes`, `threshold_count` e `observed_seconds`.
- Per la continuità, `snapshot_age_seconds`, `report_age_seconds`, `snapshot_timeout_minutes`, `report_timeout_minutes`, `report_supported`, `report_failed`, `snapshot_failed` e `coverage_pct` del giorno chiuso precedente, se disponibile.

L’attributo `rule_data_gap.last_success` è il timestamp ISO 8601 dell’ultima lettura dell’unità accettata dal coordinatore. Rimane visibile dopo un errore cloud. Può essere assente prima della prima valutazione. Il Recorder esclude `evidence`, `start`, `end` e `last_success`.

## Sensori binari per unità

| Chiave | Nome | `on` | `off` | Sconosciuto |
|---|---|---|---|---|
| `error` | Errore attivo | `isInError` o `IsInError` vero | campo falso | campo assente o non interpretabile |
| `connected` | Connessione unità al cloud | `isConnected` vero | `isConnected` falso | stato non noto |
| `Power` | Abilitazione macchina | campo booleano vero | campo booleano falso | campo assente/non interpretabile |
| `ForcedHotWaterMode` | Forzatura ACS | attiva | non attiva | campo assente/non interpretabile |
| `ProhibitHotWater` | ACS inibita | inibita | non inibita | campo assente/non interpretabile |
| `control_enabled` | Modifiche abilitate | opzione HA attiva | disabilitata | entità indisponibile se manca l’unità |
| `test_for_unit` | Collaudo associato alla pompa | sessione corrente o conservata per questa unità | nessuna sessione per questa unità | gestore del Collaudo non caricato |

La vista Assistenza usa `test_for_unit` per nascondere la sessione dell’account quando riguarda un’altra pompa. Se disabiliti il sensore, rigenera la vista dopo averlo riattivato.

I campi booleani accettano anche le stringhe `true` e `false` senza distinzione tra maiuscole e minuscole. `control_enabled` riporta l’opzione locale, disattivata per impostazione predefinita.

## Collaudo diagnostico

Il dispositivo «Collaudo diagnostico» raccoglie le letture ordinarie della sessione. In assenza di una sessione, avanzamento, tempo trascorso e residuo valgono zero. Restano visibili lo stato e la persistenza. Gli altri sensori hanno valore sconosciuto.

| Chiave | Nome | Unità / stati | Significato |
|---|---|---|---|
| `test_progress` | Collaudo · Avanzamento | % | Percentuale della durata trascorsa. |
| `test_elapsed` | Collaudo · Tempo trascorso | min | Timer locale arrotondato a 0,1 min. |
| `test_remaining` | Collaudo · Tempo residuo | min | Arrotondato a 0,1 min. Vale zero fuori dalla sessione attiva. |
| `test_duration` | Collaudo · Durata prevista | min | 20 o 60. |
| `test_end` | Collaudo · Fine prevista | timestamp | Termine pianificato. |
| `test_status` | Collaudo · Stato | `non_avviato`, `in_esecuzione`, `completato`, `parziale`, `interrotto`, `fallito` | Stato sessione, localizzato in UI. |
| `test_success`, `test_failed` | Acquisizioni riuscite/fallite | conteggio | Conteggio delle acquisizioni della sessione. |
| `test_last_acquisition` | Collaudo · Ultima acquisizione | timestamp | Ultima acquisizione, sconosciuta finché manca una lettura. |
| `test_history` | Collaudo · Storico errori | `available`, `unavailable`, `unsupported`, `unknown` | Accessibilità durante la sessione. |
| `test_storage` | Collaudo · Persistenza | `regular`, `pending`, `error` | Stato del salvataggio del report. |
| `test_cloud` | Collaudo · Connessione cloud | `unknown`, `operativa`, `unavailable` | Connettività delle letture. |
| `test_quality` | Collaudo · Qualità raccolta | `inconcludente`, `parziale`, `raccolta_strutturale` | Meno di due acquisizioni riuscite danno `inconcludente`. Errori, perdite o dati invalidi possono dare `parziale`. |
| `test_dropped` | Collaudo · Osservazioni perse | conteggio | Osservazioni perse durante la raccolta. |
| `test_reason` | Collaudo · Motivo di arresto | `deadline`, `user`, `reload_or_restart`, `shutdown`, `queue_full`, `capacity`, `storage_error`, `processing_error`, `rate_limited`, `reauth_required`, `repeated_errors`, `control_permissions_changed` | Sconosciuto fino alla registrazione del motivo di arresto. |
| `test_checks_passed`, `test_checks_failed`, `test_checks_unknown` | Collaudo · Controlli PASS/FAIL/non verificabili | conteggio | Sconosciuti durante la raccolta. Il terzo conteggio include `UNKNOWN`, `UNSUPPORTED` e `INCONCLUSIVE`. |
| `test_stop` | Collaudo · Interrompi collaudo | pulsante | Interrompe la raccolta locale. Disponibile mentre la sessione è attiva e accetta dati. |

## Diagnostica nativa di un dispositivo

In **Impostazioni → Dispositivi e servizi → Dispositivi**, apri il singolo
dispositivo Ecodan e scegli **⋮ → Scarica diagnostica**. Home Assistant crea
un report legato a quel dispositivo, indipendente dal report dell’integrazione
e dal report del Collaudo. Non crea sensori o entità persistenti.

Il report usa il contesto già acquisito. Se i dati sono validi e non è attivo
un Collaudo, può effettuare una singola lettura monitor ATW su richiesta con la
sessione esistente. Non causa polling periodico aggiuntivo e non invia comandi.
L’inventario delle serie è anonimo e riguarda solo i report acqua ed energia
già ricevuti. Indica l’ora di acquisizione dell’ultimo report acqua e dei
report energia per le due date più recenti disponibili. Il download non
richiede altri grafici.

Nel JSON le indicazioni seguenti descrivono i campi del report.

- `sections` conta per sezione le voci esaminate e quelle che il Collaudo oscurerebbe. Gli alias storici non sono recuperabili.
- `numeric_candidate` indica un numero tra 0 e 100 con un nome che suggerisce litri al minuto. L’unità va verificata.
- `numeric_unit_unknown` indica che un nome come `FlowRate` manca di unità esplicita. Il valore viene omesso.
- `boolean_candidate` segnala un possibile stato acceso o spento. Non quantifica i kWh assorbiti.
- `metadata_only` indica una caratteristica, un indizio o una serie. Non prova che una resistenza sia accesa.
- `null` o `unverified` segnalano un valore mancante o non interpretabile. Nessuno dei due equivale a zero o spento.
- `truncated` è vero quando l’inventario è parziale. Vengono mostrati al massimo 32 candidati per fonte.

Il riconoscimento usa un vocabolario limitato. Una lista vuota non esclude
altri nomi o fonti. I nomi delle chiavi riconosciute sono normalizzati.
Nei sottooggetti e nelle serie vengono esaminati solo i nomi, senza valori.
