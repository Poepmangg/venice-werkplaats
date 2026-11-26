# Telegram: verzendprocedure

1. Controleer het gekozen eigen account en de actuele stop, wachttijd en unknown/sending-status. Gebruik de bestaande workflow voor Tegridy en de eigen lokale sessie voor native accounts (James X, James Xx, Pieter Post); kopieer geen sessies of sleutels.
2. Gebruik uitsluitend namen uit de aangeleverde lijst. Controleer het profiel: persoonlijk account, geen bot, groep, kanaal, verwijderd profiel of eigen account. Ongeldige profielen overslaan en reden vastleggen.
3. Vergelijk zowel gebruikersnaam als Telegram-identiteit met de gedeelde historie. Reserveer één afzender per ontvanger vóór het verzenden. Controleer het gezamenlijke dagquotum en de tijd sinds de laatste poging. De rotatie is Tegridy → James X → James Xx → Pieter Post; een geweigerd account gaat vier uur op slot (cooldown 14400 s, na herhaalde PeerFloodError) en de ronde schuift door naar het volgende account.
4. Toon het concrete voorbeeld met afzender, ontvangers en volledige tekst. Behoud de exacte tekst en de controlecode van dat voorbeeld.
5. Verwerk één poging tegelijk. Leg sent, definitief geweigerd of unknown eerlijk vast. Native verzendingen moeten ook in de gedeelde bronhistorie staan; een lokale native batch is geen Tegridy-workflowbatch.
6. Stop de lopende poging zodra Telegram een beperking of onzekerheid meldt en zet dat account vier uur op slot. Binnen dezelfde ronde schuift de lijst door naar het volgende account in de rotatie; de openstaande regel blijft `pending` en houdt zijn foutsoort. Een ronde stopt volledig zodra alle accounts op slot staan. Nooit een geweigerde regel als verzonden boeken.

Bronnen voor de actuele stand: Telegram-beheer in South Farm, de oorspronkelijke campagnehistorie en de batchstatus. De twee terugkerende planningen staan gepauzeerd. Alleen toevoegen aan deze map of aan de ontvangerslijst activeert geen verzending.
