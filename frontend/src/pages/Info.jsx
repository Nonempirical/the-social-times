import { t } from '../i18n.js'

const TEXT = {
  about: ['About us', 'The Social Times is a student research prototype (Interaction & AI, University of Gothenburg). It turns public social media posts from the people you care about into a short printed magazine, so you can stay connected while spending less time online.'],
  legal: ['Legal Notice', 'Research prototype for a university course. Only public Instagram profiles are read, posts are cached on the study server for the duration of the study and deleted afterwards. Printed issues are for personal use by study participants only.'],
  contact: ['Contact', 'Questions about the study? Please contact the study team at the address given in your participant information sheet.'],
}

export default function Info({ page }) {
  const [title, body] = TEXT[page]
  return (
    <div className="page prose">
      <h1>{t(title)}</h1>
      <p>{t(body)}</p>
    </div>
  )
}
