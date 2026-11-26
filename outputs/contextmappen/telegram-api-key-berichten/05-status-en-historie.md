# Telegram: statusmoment 26 november 2026, 17:50

Dit is een gedateerde momentopname, geen live vrijgave. Controleer altijd de actuele campagne- en batchstatus vóór een nieuwe actie.

## Stand van vandaag

Tien berichten bevestigd verstuurd op 25 november: @only10u, @MomoApiKey en @mikizhu vanaf Tegridy; @nodexi88, @jaohuiai en @Triumph1701 vanaf James Xx; @Ding_DingCat, @metarouters9981, @medanthomas en @Gengxiai vanaf Pieter Post. Elk account haalt ongeveer vier berichten en valt dan met `PeerFloodError` dicht: Tegridy 15:05 en 16:05, James X 15:06 en 16:06, James Xx 15:10 en 16:07, Pieter Post 16:44.

Er zijn vandaag 14 berichten verzonden: 3 vanaf Tegridy, 8 vanaf James X en James Xx samen, 3 vanaf Pieter Post. De laatste geslaagde verzending is 13:07:14 naar @abingyyds (James X, `message_id` 1706). Om 13:09:13 viel James X dicht met `PeerFloodError` en sloot de ronde met "alle accounts beperkt".

De laptop ging daarna in slaapstand; tussen 13:09 en 17:28 staat er niets in `ronde.log`. Na het ontwaken zijn om 17:28 tot 17:33 alle vier de accounts opnieuw geprobeerd en alle vier vielen ze direct dicht, ondanks de rust van ruim vier uur. Daarom staat de uitvoering nu stil met `blocked` en rust alles tot **27 november 08:00**.

## Gewijzigd beleid na deze dag

De vaste cooldown van vier uur was te kort: elk account valt na een paar berichten dicht en een lange stilte hielp niet. De rust loopt nu per account op bij herhaald `PeerFloodError`: 4, 8, 16 en daarna 24 uur (`RUSTTRAP` in `campagne_verzenden.py`). Een geslaagde verzending zet de teller van dat account terug. Vallen in één ronde alle accounts dicht, dan sluit de dag met `rust_tot` en probeert de cron niet elke 30 minuten opnieuw tot 08:00. De grens van 20 per dag blijft staan; vandaag is het bij 14 gebleven.

Er zijn 49 bevestigde bronverzendingen in totaal, waarvan 10 op deze AWS-tekstfamilie; 418 bronregels staan nog open, 180 uitgesloten, 48 overgeslagen, 2 definitief geweigerd. Het historische totaal is niet het aantal AWS-berichten.

## Tekst

De opening is sinds 26 november Engels en noemt Fable 5.2 en Mythos 5.2 met hun eigen 13k RPM en 4M ITPM, plus de 40%-prijs. Geen verhaal, geen inleiding. Limieten hangen aan het model: Opus 5.5 en Sonnet 5.5 hebben 10M ITPM.

De tekst is op 26 november herschreven naar Engels (zie `02-aanbod-en-tekst.md`). Nieuwe ontvangers krijgen die korte Engelse versie met de cijfers. "bro" is in het Engels niet meer nodig. De tien al verzonden AWS-berichten hebben de oude formulering met `10M TPM / 10K RPM`; die blijven staan en worden niet nagestuurd. De antwoordflow accepteert beide versies als “huidige aanbieding”, zodat reacties op de oude tekst ook worden opgepakt.

## Antwoordflow

Eén antwoord end-to-end bewezen op 25 november: @mikizhu stuurde `impossible` op het campagnebericht, het concept is verstuurd vanaf Tegridy en de lead staat op `waiting`. De flow is daarna niet meer actief getest omdat de accounts dichtzaten.

De teksten zijn op 25 november in drie stappen teruggebracht: van 300 naar 119, naar 79 tekens met alleen capaciteiten, en daarna naar 107 tekens in nonchalante spreektaal met bro, de vier modellen, 13k RPM, 4M tot 10M ITPM en de 0,4-prijs. De vier vaste vervolgteksten zijn sinds 26 november Engels en één regel. De hash van 17:56 is `a422c08ffd7b0537196d1da864a6c35121b6930c77561db50519c3023e3c73a9`. De lange versie blijft als `antwoord_teksten` geldig voor de tien verzendingen van vandaag, zodat antwoorden daarop nog worden herkend. Oudere hashes blijven in het bestand als historie.

## Openstaand werk

- De werkplek is sinds 26 november 12:50 bereikbaar via een openbare https-tunnel met eigen wachtwoord, als gebruikersdienst `south-farm-tunnel.service`. De naam wisselt bij een herstart en staat in `tunnel-url.txt`. Dit is geen 24/7: slaapt de laptop, dan is de link weg.
- @Estoken en @ualmo staan in een aparte handmatige wachtrij (`handmatig-berichten.json`). Hun oorspronkelijke bericht is de Azure-tekst en valt dus buiten de automatische antwoordflow, maar ze wachten wel op antwoord; de teksten zijn herschreven naar de AWS-aanbieding.
- De cron `*/30` blijft lopen maar doet niets tot 27 november 08:00; dan pakt hij het eerst vrije account en verstuurt de nieuwe Engelse opener. Bij herhaald `PeerFloodError` loopt de rusttrap verder op en sluit de dag opnieuw zodra alles dichtvalt.
- De specpagina `outputs/agentplatform/static/index.html` toont de limieten per model sinds 26 november 12:00; de eerdere TODO daarover is afgerond.
- De `Dockerfile` kopieerde vijf modules niet mee, waardoor `import app` in de container stukliep. Alle benodigde modules staan er nu in, de image bouwt en `import app` slaagt. Publiceren op een cloudserver is nog niet gedaan: er is geen git-repository en geen Render-account of token, `autoDeployTrigger` staat op `off`.

## Antwoordwachtrij

Reageren staat sinds 26 november uit op verzoek van de eigenaar: alleen originele berichten. In `ronde.sh` staan `antwoorden.py` en `antwoord-handmatig.py` daarom uitgecommentarieerd; alleen `campagne_verzenden.py --limit 20` draait. De wachtrij blijft gevuld.

`antwoord-handmatig.py` stuurt deze wachtrij vanaf het oorspronkelijke account, respecteert dezelfde daglimiet, tussenruimte en accountrust, en zet de lead op `sent`. Wie de regels weer aanzet, laat hem na de normale antwoordronde en vóór nieuwe campagneberichten lopen, zodat warme gesprekken voorgaan.

Bewijs: `ronde.log` en `verzonden-2026-11-25.log` in `~/.openclaw/workspace/clawx-telegram-campagne`, de campagne-JSON en de workflow-database.
