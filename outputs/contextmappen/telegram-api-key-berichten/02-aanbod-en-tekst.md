# Telegram: aanbod en opening

Actuele tekst sinds 26 november 2026, 11:35: Engels, 102 tekens. Opdracht van de gebruiker: overal kort op reageren, zelf de keys aanbieden dus geen tegoed of quota, en de tegenpartij moet zelf met het platform komen. Voortaan wordt tegen iedereen Engels gesproken, ook als iemand Chinees schrijft. De limieten staan per model en niet per account.

AWS Bedrock Claude keys, Fable 5.2 and Mythos 5.2, 13k RPM, 4M ITPM each, 40% of AWS list. Interested?

Varianten (nooit twee keer dezelfde na elkaar):

1. AWS Bedrock Claude keys, Fable 5.2 and Mythos 5.2, 13k RPM, 4M ITPM each. 40% of AWS list, LTC or USDT.
2. AWS Bedrock Claude keys, Fable 5.2 13k RPM 4M ITPM, Opus 5.5 10M ITPM for bulk, 40% of AWS list.
3. Mythos 5.2 needs approval, Fable 5.2 does not. 13k RPM, 4M ITPM each, 40% of AWS list price.

De cijfers horen bij het model, dus nooit 10M aan Fable 5.2 of Mythos 5.2 toeschrijven en nooit 4M aan Opus 5.5 of Sonnet 5.5. "each" betekent per model, niet per account.

Stijlregels: antwoord eerst, daarna hooguit één vraag. Eén idee per bericht, dus nooit antwoord, prijs, betaalmethode en platformvraag stapelen. Geen tegoed, quota of opwaarderen: het is een key die de ander zelf gebruikt. Prijs (40% van AWS list price, LTC of USDT) alleen als erom gevraagd wordt. Platform niet opnieuw vragen als het al genoemd is. Geen opvuller aan het begin, "bro" hooguit één keer per gesprek. Geen middenstreepjes (— of –), gebruik een komma of een punt.

Chinese historie van 25 november (107 tekens), blijft naslag:

兄弟，有 AWS Bedrock 的 Claude 密钥。Fable 5.2、Mythos 5.2、Opus 5.5、Sonnet 5.5，13k RPM，4M 到 10M ITPM，官方价 0.4 倍。有兴趣吗？

Vorige, langere versie (300 tekens):

兄弟，我有 AWS Bedrock 的 Claude 密钥。Fable 5.2 / Mythos 5.2 打的是质量和延迟：agentic 长任务、长推理链、还有单独的 fast mode，配上 prompt caching 成本也压得住；Mythos 5.2 要资格验证。Fable 5.2 每个模型一个独立限流桶，Scale 下 13k RPM / 4M ITPM，真正卡的是 4M 输入 tokens/分钟，不是 RPM；再高只能走 Custom 找 AWS，ramp limit 还得慢慢加。要跑量就走 Opus 5.5 / Sonnet 5.5，同样口径下是 10M ITPM。有兴趣吗？

## Wat de tekst zegt, en waarom zo

De opening noemt Fable 5.2, Mythos 5.2, 13k RPM, 4M ITPM en de 0,4-prijs in één regel. Onderstaande punten zijn de onderbouwing en bruikbaar in een vervolgvraag; ze hoeven niet allemaal in één bericht.

De opening noemt RPM en ITPM kort, zonder uitleg. Op AWS Bedrock is de limiet een per-model bucket met een input-token-plafond; het aantal requests is daarvan afgeleid en zelden de beperkende factor. Daarom staan de cijfers bij het model dat ze heeft en niet als accountgarantie.

- **Fable 5.2 / Mythos 5.2 = kwaliteit en latency.** Positioneren op agentic werk dat dagen doorloopt, lange redeneerketens, fast mode als apart product, en prompt caching als kostenrem. Geen volumebelofte.
- **4M input-tokens/min is het echte plafond, niet de RPM.** Op de Scale-laag staat 13.000 RPM tegenover 4M ITPM; wie 13.000 requests doet, zit met gemiddeld 300 input-tokens per request al aan de tokengrens. Meer vraagt Custom via AWS.
- **Ramp limits serieus nemen.** Ook onder de limiet kan een plotselinge piek 429 geven; één stap per minuut omhoog, bulkwerk gespreid starten.
- **Buckets gescheiden houden.** Fable 5.2 heeft een eigen bucket; Fable 5.1 en Fable 5 delen er één, en Mythos deelt er weer één. Nooit als één pot capaciteit voorstellen.
- **Fast mode is een apart product.** Eigen bucket, eigen ramp limits, eigen (dubbele) prijs, alleen op 5.2.
- **Prompt caching verplicht voorschrijven.** `cache_read_input_tokens` tellen niet mee voor ITPM en niet voor ramp limits; bij 80% cache-hit is de effectieve doorvoer een veelvoud van de limiet.
- **Bulk gaat naar Opus 5.5 of Sonnet 5.5.** Daar zit 10M ITPM op dezelfde 13k RPM; nooit 10M bij Fable of Mythos zetten en nooit 4M bij Opus of Sonnet.
- **Mythos 5.2 deelt het onderliggende model met Fable 5.2**, met andere safeguards en toegang via het Anthropic Cyber/Life Sciences Verification Program. Daarom dezelfde 13k RPM en 4M ITPM, maar wel met de vermelding dat het toegang moet worden aangevraagd; variant 3 zegt dat expliciet.

Bewijsgrond (november 2026): AWS-modelkaarten Fable 5.2 en Mythos 5.2; AWS General Reference-quotapagina (Fable 5.2 cross-region en global cross-region 10.000.000 TPM, Fable 5.1 idem, Fable 5 4.000.000; `bedrock-mantle`-endpoint input 2M/5M, output 200k/500k); AWS service-tierpagina (Reserved/Priority/Standard/Flex, Reserved minima 100.000 input-TPM en 10.000 output-TPM, 99,5% uptime-target, 1 of 3 maanden); Anthropic platformdocumentatie `rate-limits` (Scale-tabellen: Fable 5.2 13.000 RPM / 4.000.000 ITPM / 800.000 OTPM, Opus 5.5 en Sonnet 5.5 13.000 RPM / 10.000.000 ITPM, Custom via sales, ramp limits, cache-aware ITPM) en `prompt-caching` (5m-write 1,25×, 1h-write 2×, read 0,025× bij 5.2) en `fast-mode` (2,5× output, $16/$80 per MTok op 5.2, niet met Batch of Priority).

De RPM van 13.000 en de ITPM van 4M staan in de Anthropic-documentatie, niet in de AWS-quotapagina; de AWS-pagina kent alleen TPM-plafonds en geen RPM-rijen voor Fable. Noem bij navraag dus per bucket het tokenplafond als grens en niet de RPM.

Prijs bij een passende vervolgvraag: 0,4 × het officiële AWS Bedrock-gebruikstarief, dus 40% van de normale gebruikskosten. Dit is geen vast bedrag per token. De opening noemt de 0,4-verhouding al. Betaling gewenst in LTC of USDT. Walletadres en USDT-netwerk zijn niet opgegeven; geen betaalgegevens verzinnen of bindende toezeggingen doen.

Oude Azure-teksten zijn historie en mogen niet opnieuw als de AWS-campagne worden verstuurd. Actuele hoofdtekst staat in het campagneplan en de geregistreerde batch; dit document is een gedateerde referentie.
