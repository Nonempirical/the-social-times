// English text is the key; each entry is [Swedish, German]. {x} marks an inserted value.
const TEXTS = {
  // frame
  Home: ['Hem', 'Start'],
  Magazines: ['Tidningar', 'Magazine'],
  Settings: ['Inställningar', 'Einstellungen'],
  Language: ['Språk', 'Sprache'],
  'Main menu': ['Huvudmeny', 'Hauptmenü'],
  'Contact us': ['Kontakta oss', 'Kontakt'],
  'About us': ['Om oss', 'Über uns'],
  'Legal Notice': ['Juridisk information', 'Rechtliche Hinweise'],
  Contact: ['Kontakt', 'Kontakt'],
  Back: ['Tillbaka', 'Zurück'],
  'You have unsaved changes': ['Du har osparade ändringar', 'Du hast ungespeicherte Änderungen'],
  'Saved.': ['Sparat.', 'Gespeichert.'],
  Undo: ['Ångra', 'Rückgängig'],
  'Save changes': ['Spara ändringar', 'Änderungen speichern'],
  'Leave without saving your changes?': ['Lämna sidan utan att spara ändringarna?', 'Seite verlassen, ohne die Änderungen zu speichern?'],
  // login
  'Log in to your account': ['Logga in på ditt konto', 'In deinem Konto anmelden'],
  'Welcome! Please enter the participant code you received from the study team.': ['Välkommen! Ange deltagarkoden du fick av studieteamet.', 'Willkommen! Bitte gib den Teilnahmecode ein, den du vom Studienteam bekommen hast.'],
  'Participant code': ['Deltagarkod', 'Teilnahmecode'],
  'e.g. P07': ['t.ex. P07', 'z. B. P07'],
  'Signing in…': ['Loggar in…', 'Anmeldung läuft…'],
  'Sign in': ['Logga in', 'Anmelden'],
  'This is a research prototype. No password is needed and no real names are required.': ['Det här är en forskningsprototyp. Du behöver varken lösenord eller ditt riktiga namn.', 'Dies ist ein Forschungsprototyp. Du brauchst weder ein Passwort noch deinen echten Namen.'],
  // home
  'Welcome back!': ['Välkommen tillbaka!', 'Willkommen zurück!'],
  'Welcome back, {name}!': ['Välkommen tillbaka, {name}!', 'Willkommen zurück, {name}!'],
  'Edit magazine': ['Redigera tidning', 'Magazin bearbeiten'],
  '{title} No. {n} is ready': ['{title} nr {n} är klar', '{title} Nr. {n} ist fertig'],
  'No issue yet': ['Inget nummer ännu', 'Noch keine Ausgabe'],
  'Your next magazine will arrive in less than a day.': ['Din nästa tidning kommer inom ett dygn.', 'Dein nächstes Magazin kommt in weniger als einem Tag.'],
  'Your next magazine will arrive in 1 day.': ['Din nästa tidning kommer om 1 dag.', 'Dein nächstes Magazin kommt in 1 Tag.'],
  'Your next magazine will arrive in {n} days.': ['Din nästa tidning kommer om {n} dagar.', 'Dein nächstes Magazin kommt in {n} Tagen.'],
  'Add the people you want to follow, then press “Print an issue now”.': ['Lägg till personerna du vill följa och tryck sedan på ”Skriv ut ett nummer nu”.', 'Füge die Personen hinzu, denen du folgen willst, und drücke dann auf „Jetzt eine Ausgabe drucken“.'],
  'Read magazine': ['Läs tidningen', 'Magazin lesen'],
  'Open full screen': ['Öppna i helskärm', 'Im Vollbild öffnen'],
  'Zoom in': ['Zooma in', 'Vergrößern'],
  'Fit page': ['Hela sidan', 'Ganze Seite'],
  'Downloading…': ['Laddar ner…', 'Wird heruntergeladen…'],
  'Download PDF': ['Ladda ner PDF', 'PDF herunterladen'],
  'Set up my magazine': ['Skapa min tidning', 'Mein Magazin einrichten'],
  'Recent issues': ['Senaste nummer', 'Letzte Ausgaben'],
  'Your printed issues will appear here.': ['Dina utskrivna nummer visas här.', 'Deine gedruckten Ausgaben erscheinen hier.'],
  '{title} issue {n}, first page': ['{title} nummer {n}, första sidan', '{title} Ausgabe {n}, erste Seite'],
  'No. {n}': ['Nr {n}', 'Nr. {n}'],
  // magazines
  '+ Create magazine': ['+ Skapa tidning', '+ Magazin erstellen'],
  'New magazine': ['Ny tidning', 'Neues Magazin'],
  Issued: ['Utgivning', 'Erscheint'],
  'Last issue': ['Senaste nummer', 'Letzte Ausgabe'],
  'not yet': ['inget ännu', 'noch keine'],
  'Edit →': ['Redigera →', 'Bearbeiten →'],
  daily: ['dagligen', 'täglich'],
  weekly: ['varje vecka', 'wöchentlich'],
  monthly: ['varje månad', 'monatlich'],
  // settings
  'Printed magazine': ['Tryckt tidning', 'Gedrucktes Magazin'],
  'These only change your printed magazine, not this website.': ['Det här ändrar bara din tryckta tidning, inte webbplatsen.', 'Das ändert nur dein gedrucktes Magazin, nicht diese Website.'],
  'Text size: {n}%': ['Textstorlek: {n} %', 'Textgröße: {n} %'],
  Typography: ['Typsnitt', 'Schriftart'],
  Profile: ['Profil', 'Profil'],
  Name: ['Namn', 'Name'],
  'Shown on your magazine': ['Visas på din tidning', 'Steht auf deinem Magazin'],
  'Email (optional)': ['E-post (valfritt)', 'E-Mail (optional)'],
  'Logged in as {code}': ['Inloggad som {code}', 'Angemeldet als {code}'],
  'Log out': ['Logga ut', 'Abmelden'],
  // editor
  'Loading…': ['Laddar…', 'Wird geladen…'],
  'Preview & print ↓': ['Förhandsvisa & skriv ut ↓', 'Vorschau & Druck ↓'],
  Magazine: ['Tidning', 'Magazin'],
  Title: ['Titel', 'Titel'],
  Daily: ['Dagligen', 'Täglich'],
  Weekly: ['Varje vecka', 'Wöchentlich'],
  Monthly: ['Varje månad', 'Monatlich'],
  Length: ['Längd', 'Länge'],
  '1 page (up to {p} posts)': ['1 sida (upp till {p} inlägg)', '1 Seite (bis zu {p} Beiträge)'],
  '{n} pages (up to {p} posts)': ['{n} sidor (upp till {p} inlägg)', '{n} Seiten (bis zu {p} Beiträge)'],
  'Instagram creators': ['Instagramkonton', 'Instagram-Konten'],
  '+ Add new group': ['+ Lägg till grupp', '+ Neue Gruppe'],
  'Group name': ['Gruppnamn', 'Gruppenname'],
  'Group name, e.g. Family': ['Gruppnamn, t.ex. Familj', 'Gruppenname, z. B. Familie'],
  Add: ['Lägg till', 'Hinzufügen'],
  Cancel: ['Avbryt', 'Abbrechen'],
  'Add a creator (public profiles only)': ['Lägg till ett konto (endast offentliga profiler)', 'Konto hinzufügen (nur öffentliche Profile)'],
  '@username or profile link': ['@användarnamn eller profillänk', '@Name oder Profil-Link'],
  'Delete group': ['Ta bort grupp', 'Gruppe löschen'],
  'Delete the group “{name}”? Its creators stay in your magazine.': ['Ta bort gruppen ”{name}”? Kontona finns kvar i din tidning.', 'Gruppe „{name}“ löschen? Die Konten bleiben in deinem Magazin.'],
  'No group': ['Ingen grupp', 'Keine Gruppe'],
  'Drag creators here, or choose this group under ⋯.': ['Dra konton hit eller välj gruppen under ⋯.', 'Ziehe Konten hierher oder wähle die Gruppe unter ⋯.'],
  '{n} posts': ['{n} inlägg', '{n} Beiträge'],
  'How often to show @{u}': ['Hur ofta @{u} ska visas', 'Wie oft @{u} gezeigt wird'],
  'Options for @{u}': ['Alternativ för @{u}', 'Optionen für @{u}'],
  Options: ['Alternativ', 'Optionen'],
  rarely: ['sällan', 'selten'],
  sometimes: ['ibland', 'manchmal'],
  normal: ['normalt', 'normal'],
  often: ['ofta', 'oft'],
  always: ['alltid', 'immer'],
  'waiting to fetch…': ['väntar på hämtning…', 'wartet…'],
  'fetching posts…': ['hämtar inlägg…', 'lädt Beiträge…'],
  error: ['fel', 'Fehler'],
  'private profile': ['privat profil', 'privates Profil'],
  'not found': ['hittades inte', 'nicht gefunden'],
  Group: ['Grupp', 'Gruppe'],
  'Use different content types for this creator': ['Använd andra innehållstyper för det här kontot', 'Andere Inhalte für dieses Konto verwenden'],
  'Load new posts': ['Hämta nya inlägg', 'Neue Beiträge laden'],
  Remove: ['Ta bort', 'Entfernen'],
  'Remove @{u} from this magazine?': ['Ta bort @{u} från tidningen?', '@{u} aus diesem Magazin entfernen?'],
  'What to print': ['Vad ska tryckas', 'Was gedruckt wird'],
  'Type of content': ['Typ av innehåll', 'Art der Inhalte'],
  Photos: ['Foton', 'Fotos'],
  'Most important to me': ['Viktigast för mig', 'Am wichtigsten für mich'],
  'Text-only posts': ['Inlägg med bara text', 'Reine Textbeiträge'],
  'Shared images & memes': ['Delade bilder & memes', 'Geteilte Bilder & Memes'],
  'Sponsored posts & ads': ['Sponsrade inlägg & reklam', 'Gesponserte Beiträge & Werbung'],
  'Life events (births, weddings, birthdays)': ['Livshändelser (födslar, bröllop, födelsedagar)', 'Lebensereignisse (Geburten, Hochzeiten, Geburtstage)'],
  'Everyday moments with family & friends': ['Vardagsstunder med familj & vänner', 'Alltagsmomente mit Familie & Freunden'],
  'Travel & holidays': ['Resor & semester', 'Reisen & Urlaub'],
  'News & current events': ['Nyheter & aktuella händelser', 'Nachrichten & aktuelle Ereignisse'],
  'Local & community news': ['Lokala nyheter & föreningsliv', 'Lokales & Nachbarschaft'],
  'Upcoming events & announcements': ['Kommande evenemang & tillkännagivanden', 'Veranstaltungen & Ankündigungen'],
  'Hobbies & creative work': ['Hobbyer & kreativt skapande', 'Hobbys & Kreatives'],
  Sports: ['Sport', 'Sport'],
  'Tips & how-tos': ['Tips & instruktioner', 'Tipps & Anleitungen'],
  'High engagement': ['Många reaktioner', 'Viele Reaktionen'],
  'In your own words': ['Med egna ord', 'In eigenen Worten'],
  "Describe what you want to see, and what you don't.": ['Beskriv vad du vill se och vad du inte vill se.', 'Beschreibe, was du sehen willst und was nicht.'],
  'Example: Show me family news like birthdays, new babies and trips. Leave out ads, memes and food photos.': ['Exempel: Visa mig familjenyheter som födelsedagar, nya bebisar och resor. Hoppa över reklam, memes och matbilder.', 'Beispiel: Zeig mir Familienneuigkeiten wie Geburtstage, Babys und Reisen. Lass Werbung, Memes und Essensfotos weg.'],
  'Advanced: what matters most': ['Avancerat: vad som väger tyngst', 'Erweitert: was am meisten zählt'],
  'Who posted it (your ranks)': ['Vem som postade (din rangordning)', 'Wer es gepostet hat (deine Rangfolge)'],
  'Matches your description': ['Passar din beskrivning', 'Passt zu deiner Beschreibung'],
  'Importance filters': ['Det som är viktigast för dig', 'Was dir am wichtigsten ist'],
  'Likes & comments': ['Gillningar & kommentarer', 'Likes & Kommentare'],
  'How recent': ['Hur nytt det är', 'Wie aktuell es ist'],
  '0 = ignore, 2 = very important.': ['0 = ignorera, 2 = mycket viktigt.', '0 = ignorieren, 2 = sehr wichtig.'],
  'Delete this magazine': ['Ta bort tidningen', 'Dieses Magazin löschen'],
  'Delete “{title}” and all its issues?': ['Ta bort ”{title}” och alla dess nummer?', '„{title}“ und alle Ausgaben löschen?'],
  'Printing…': ['Skriver ut…', 'Wird gedruckt…'],
  'Print an issue now': ['Skriv ut ett nummer nu', 'Jetzt eine Ausgabe drucken'],
  'Still loading posts from {x}. You can print once everyone has loaded.': ['Hämtar fortfarande inlägg från {x}. Du kan skriva ut när alla har laddats.', 'Beiträge von {x} werden noch geladen. Du kannst drucken, sobald alle geladen sind.'],
  'The AI is reading your posts ({n} left). You can print when it is done.': ['AI:n läser dina inlägg ({n} kvar). Du kan skriva ut när den är klar.', 'Die KI liest deine Beiträge (noch {n}). Du kannst drucken, sobald sie fertig ist.'],
  'The AI is still reading your posts.': ['AI:n läser fortfarande dina inlägg.', 'Die KI liest deine Beiträge noch.'],
  'No. {n} is ready.': ['Nr {n} är klart.', 'Nr. {n} ist fertig.'],
  'Next automatic issue: {d}': ['Nästa automatiska nummer: {d}', 'Nächste automatische Ausgabe: {d}'],
  // live preview
  'Live preview': ['Förhandsvisning', 'Live-Vorschau'],
  'Previous page': ['Föregående sida', 'Vorherige Seite'],
  'Next page': ['Nästa sida', 'Nächste Seite'],
  'Page {a} / {b}': ['Sida {a} / {b}', 'Seite {a} / {b}'],
  'Hover over or touch the page to see it at printed size.': ['Håll muspekaren över sidan eller tryck på den för att se den i tryckt storlek.', 'Fahre über die Seite oder tippe sie an, um sie in Druckgröße zu sehen.'],
  'Size looks off?': ['Stämmer inte storleken?', 'Stimmt die Größe nicht?'],
  Done: ['Klar', 'Fertig'],
  'Hold a bank card against the screen and move the slider until the box is as wide as the card.': ['Håll ett bankkort mot skärmen och dra reglaget tills rutan är lika bred som kortet.', 'Halte eine Bankkarte an den Bildschirm und bewege den Regler, bis das Feld so breit ist wie die Karte.'],
  'Match the box to a bank card': ['Anpassa rutan till ett bankkort', 'Feld an eine Bankkarte anpassen'],
  // chosen posts
  'Hover over or tap a post to see why it was chosen.': ['Håll muspekaren över eller tryck på ett inlägg för att se varför det valdes.', 'Fahre über einen Beitrag oder tippe ihn an, um zu sehen, warum er ausgewählt wurde.'],
  'Save to apply your new description.': ['Spara för att använda din nya beskrivning.', 'Speichere, um deine neue Beschreibung anzuwenden.'],
  'Why is this post by {x} here?': ['Varför är inlägget av {x} här?', 'Warum ist dieser Beitrag von {x} hier?'],
  'Stands out for: {x}': ['Sticker ut genom: {x}', 'Sticht heraus durch: {x}'],
  'Left out: {x}': ['Utelämnat: {x}', 'Weggelassen: {x}'],
  'Left out: other posts scored higher': ['Utelämnat: andra inlägg fick högre poäng', 'Weggelassen: andere Beiträge hatten mehr Punkte'],
  'not counted': ['räknas inte', 'zählt nicht'],
  'by keywords, not AI': ['med nyckelord, inte AI', 'nach Stichwörtern, nicht per KI'],
  'Left out: enough other posts by {x}': ['Utelämnat: redan nog med inlägg av {x}', 'Weggelassen: schon genug Beiträge von {x}'],
  'Not included ({n})': ['Inte med ({n})', 'Nicht dabei ({n})'],
  'Posts that are not included': ['Inlägg som inte är med', 'Beiträge, die nicht dabei sind'],
  Close: ['Stäng', 'Schließen'],
  '(no caption)': ['(ingen bildtext)', '(kein Text)'],
  'Score {n}': ['Poäng {n}', 'Punkte {n}'],
  // messages from the server
  'Issue not found': ['Numret hittades inte', 'Ausgabe nicht gefunden'],
  'Something went wrong': ['Något gick fel', 'Etwas ist schiefgelaufen'],
  'Please log in again': ['Logga in igen', 'Bitte melde dich erneut an'],
  'Please log in with your participant code.': ['Logga in med din deltagarkod.', 'Bitte melde dich mit deinem Teilnahmecode an.'],
  'Participant codes are 2-20 letters or digits, e.g. P07.': ['Deltagarkoder har 2–20 bokstäver eller siffror, t.ex. P07.', 'Teilnahmecodes haben 2–20 Buchstaben oder Ziffern, z. B. P07.'],
  'Unknown participant code.': ['Okänd deltagarkod.', 'Unbekannter Teilnahmecode.'],
  "That doesn't look like an Instagram username.": ['Det ser inte ut som ett Instagramnamn.', 'Das sieht nicht nach einem Instagram-Namen aus.'],
  '@{x} is already in this magazine.': ['@{x} finns redan i tidningen.', '@{x} ist schon in diesem Magazin.'],
  'Still loading posts from {x}.': ['Hämtar fortfarande inlägg från {x}.', 'Beiträge von {x} werden noch geladen.'],
  'This profile is private. Only public profiles can be included.': ['Profilen är privat. Bara offentliga profiler kan tas med.', 'Dieses Profil ist privat. Nur öffentliche Profile können aufgenommen werden.'],
  'No Instagram profile with this name.': ['Det finns ingen Instagramprofil med det namnet.', 'Es gibt kein Instagram-Profil mit diesem Namen.'],
  'Instagram asked us to slow down. Retrying automatically.': ['Instagram bad oss sakta ner. Vi försöker igen automatiskt.', 'Instagram bittet um eine Pause. Wir versuchen es automatisch erneut.'],
  'Unexpected error while fetching. Will retry later.': ['Oväntat fel vid hämtning. Vi försöker igen senare.', 'Unerwarteter Fehler beim Laden. Wir versuchen es später erneut.'],
  'photos are switched off': ['foton är avstängda', 'Fotos sind ausgeschaltet'],
  'videos are switched off': ['videor är avstängda', 'Videos sind ausgeschaltet'],
  'text-only posts are switched off': ['inlägg med bara text är avstängda', 'reine Textbeiträge sind ausgeschaltet'],
  'sponsored posts are switched off': ['sponsrade inlägg är avstängda', 'gesponserte Beiträge sind ausgeschaltet'],
  'shared images are switched off': ['delade bilder är avstängda', 'geteilte Bilder sind ausgeschaltet'],
  'your description excludes this': ['din beskrivning utesluter detta', 'deine Beschreibung schließt das aus'],
  'no keyword match': ['inget nyckelord matchar', 'kein Stichwort passt'],
  'no description given': ['ingen beskrivning', 'keine Beschreibung'],
  'mentions {x}': ['nämner {x}', 'erwähnt {x}'],
  'you excluded {x}': ['du har uteslutit {x}', 'du hast {x} ausgeschlossen'],
  // info pages
  'The Social Times is a student research prototype (Interaction & AI, University of Gothenburg). It turns public social media posts from the people you care about into a short printed magazine, so you can stay connected while spending less time online.': ['The Social Times är en forskningsprototyp av studenter (Interaction & AI, Göteborgs universitet). Den gör en kort tryckt tidning av offentliga inlägg från människor du bryr dig om, så att du kan hålla kontakten och vara mindre online.', 'The Social Times ist ein studentischer Forschungsprototyp (Interaction & AI, Universität Göteborg). Er macht aus öffentlichen Beiträgen von Menschen, die dir wichtig sind, ein kurzes gedrucktes Magazin, damit du in Kontakt bleibst und weniger Zeit online verbringst.'],
  'Research prototype for a university course. Only public Instagram profiles are read, posts are cached on the study server for the duration of the study and deleted afterwards. Printed issues are for personal use by study participants only.': ['Forskningsprototyp för en universitetskurs. Endast offentliga Instagramprofiler läses. Inläggen sparas på studiens server under studien och raderas därefter. Tryckta nummer är endast för studiedeltagarnas personliga bruk.', 'Forschungsprototyp für einen Universitätskurs. Es werden nur öffentliche Instagram-Profile gelesen. Beiträge werden für die Dauer der Studie auf dem Studienserver gespeichert und danach gelöscht. Gedruckte Ausgaben sind nur für den persönlichen Gebrauch der Teilnehmenden.'],
  'Questions about the study? Please contact the study team at the address given in your participant information sheet.': ['Frågor om studien? Kontakta studieteamet via adressen i din deltagarinformation.', 'Fragen zur Studie? Wende dich bitte an das Studienteam unter der Adresse in deinem Informationsblatt.'],
}
export const LANGS = { en: 'English', sv: 'Svenska', de: 'Deutsch' }
const LOCALES = { en: 'en-GB', sv: 'sv-SE', de: 'de-DE' }

const browser = (navigator.language || 'en').slice(0, 2)
let lang = localStorage.getItem('st_lang') || (LANGS[browser] ? browser : 'en')
document.documentElement.lang = lang

export const getLang = () => lang
export const locale = () => LOCALES[lang]
export function setLang(l) {
  lang = l
  localStorage.setItem('st_lang', l)
  document.documentElement.lang = l
}

export function t(text, values = {}) {
  const entry = TEXTS[text]
  const s = (lang === 'sv' ? entry?.[0] : lang === 'de' ? entry?.[1] : null) || text
  return s.replace(/\{(\w+)\}/g, (m, k) => values[k] ?? m)
}

// Server messages with a name or word list inside.
const PATTERNS = ['@{x} is already in this magazine.', 'Still loading posts from {x}.', 'mentions {x}', 'you excluded {x}']
  .map((p) => [p, new RegExp(`^${p.replace(/\./g, '\\.').replace('{x}', '(.+)')}$`)])
export function tServer(msg) {
  if (!msg || TEXTS[msg]) return t(msg || '')
  if (msg.includes('; ')) return msg.split('; ').map(tServer).join('; ')
  for (const [p, re] of PATTERNS) {
    const m = msg.match(re)
    if (m) return t(p, { x: m[1] })
  }
  return msg
}
