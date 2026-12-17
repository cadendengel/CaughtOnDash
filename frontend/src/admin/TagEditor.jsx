import {
  CHIP_LIST,
  FORM_ACTIONS,
  GHOST_BTN,
  PRIMARY_BTN,
  SECONDARY_BTN,
  TAG_FIELD_LABEL,
  TAG_INPUT,
  TAG_PILL,
  TAG_ROW,
} from '../ui'
import { getTagColorClass, normalizeTagObjects } from '../videoFormat'

// The admin tag editor under a post's tag pills. edits is the unsaved tag
// list (falls back to the post's tags), draft the text in the input. Callers
// also pass videoId; the callbacks are already bound to it.
export function TagEditor({ tags, edits, draft, saving, onDraft, onAdd, onRemove, onSave, onCollapse }) {
  const currentTags = normalizeTagObjects(edits || tags || [])
  const draftValue = draft || ''

  return (
    <div className="mt-1 grid gap-2 rounded-panel border border-ink/[0.06] bg-ink/[0.03] p-3">
      <div className="flex items-center justify-between gap-2">
        <span className={TAG_FIELD_LABEL}>Edit tags</span>
        <button type="button" className={GHOST_BTN} onClick={() => onCollapse()}>
          Collapse
        </button>
      </div>

      <div className={CHIP_LIST}>
        {currentTags.map((tag, index) => (
          <span key={`${tag.text}-${index}`} className={`${TAG_PILL} ${getTagColorClass(tag.source)}`}>
            {tag.text}
            <button type="button" className="cursor-pointer border-none bg-transparent p-0 text-base leading-none text-inherit" onClick={() => onRemove(index)}>
              ×
            </button>
          </span>
        ))}
      </div>

      <div className={TAG_ROW}>
        <input
          type="text"
          className={TAG_INPUT}
          value={draftValue}
          onChange={(event) => onDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter') {
              event.preventDefault()
              onAdd()
            }
          }}
          placeholder="Add an admin tag"
        />
        <button type="button" className={SECONDARY_BTN} onClick={() => onAdd()}>
          Add
        </button>
      </div>

      <div className={`${FORM_ACTIONS} mt-0`}>
        <button type="button" className={PRIMARY_BTN} onClick={() => onSave()} disabled={saving}>
          {saving ? 'Saving...' : 'Save tags'}
        </button>
      </div>
    </div>
  )
}
