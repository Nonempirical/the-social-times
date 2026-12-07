import { t } from '../i18n.js'

// One place to save: appears at the bottom of the screen only when something changed.
export default function SaveBar({ dirty, msg, onSave, onUndo }) {
  if (!dirty && !msg) return null
  return (
    <div className="savebar" role="status">
      <span>{dirty ? t('You have unsaved changes') : t(msg)}</span>
      {dirty && (
        <span className="actions">
          <button className="btn" onClick={onUndo}>{t('Undo')}</button>
          <button className="btn primary" onClick={onSave}>{t('Save changes')}</button>
        </span>
      )}
    </div>
  )
}
