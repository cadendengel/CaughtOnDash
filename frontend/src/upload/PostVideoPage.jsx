import {
  CARD,
  CHIP_LIST,
  FORM_ACTIONS,
  FORM_MESSAGE_ERROR,
  FORM_MESSAGE_SUCCESS,
  PAGE_CONTENT,
  PAGE_HEADING,
  PRIMARY_BTN,
  SECONDARY_BTN,
  TAG_FIELD_LABEL,
  TAG_INPUT,
  TAG_PILL,
  TAG_ROW,
  UPLOAD_FIELDS,
  VISIBILITY_OPTIONS,
} from '../ui'
import { DESCRIPTION_MAX_LENGTH } from '../textLimits'
import { MAX_UPLOAD_BYTES } from '../uploadLimits'
import { getTagColorClass } from '../videoFormat'

// The Post Video form. Its state lives in useUploadForm, called by App, so a
// draft survives switching pages; `form` is that hook's return value.
export function PostVideoPage({ form, onBack }) {
  return (
    <section className={PAGE_CONTENT}>
      <div className={PAGE_HEADING}>
        <h2>Post Video</h2>
        <p>Upload a dashcam clip and add details for the feed.</p>
      </div>

      <form className={`${CARD} grid gap-4 p-6 ${UPLOAD_FIELDS}`} onSubmit={form.handleUploadSubmit}>
        <label>
          <span>Title</span>
          <input
            type="text"
            value={form.uploadTitle}
            onChange={(event) => form.setUploadTitle(event.target.value)}
            maxLength={255}
            placeholder="Late-night freeway clip"
          />
        </label>

        <label>
          <span>Description</span>
          <textarea
            value={form.uploadDescription}
            onChange={(event) => form.setUploadDescription(event.target.value)}
            placeholder="Tell people what happened..."
            rows="4"
            maxLength={DESCRIPTION_MAX_LENGTH}
          />
        </label>

        {/* Every upload used to be public, with no way to say otherwise --
            including footage showing another driver's plate and your own GPS
            burned into every frame. */}
        <fieldset className="grid gap-2">
          <legend className="mb-1 font-semibold text-ink">Who can see it</legend>
          {VISIBILITY_OPTIONS.map(([value, label, note]) => (
            <label key={value} className="flex cursor-pointer items-start gap-3 rounded-control border border-ink/10 bg-white/70 px-4 py-3">
              <input
                type="radio"
                name="visibility"
                value={value}
                checked={form.uploadVisibility === value}
                onChange={() => form.setUploadVisibility(value)}
                className="mt-1"
              />
              <span className="grid gap-0.5">
                <span className="font-semibold text-ink">{label}</span>
                <span className="text-[0.86rem] font-normal text-muted">{note}</span>
              </span>
            </label>
          ))}
        </fieldset>

          <div className="mt-2 grid gap-2">
            <span className={TAG_FIELD_LABEL}>Tags</span>
            <div className={TAG_ROW}>
              <input
                type="text"
                className={TAG_INPUT}
                value={form.uploadTagDraft}
                onChange={(event) => form.updateUploadTagDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter') {
                    event.preventDefault()
                    form.addUploadTag()
                  }
                }}
                placeholder="Add a tag and press Enter"
              />
              <button type="button" className={SECONDARY_BTN} onClick={form.addUploadTag}>
                Add
              </button>
            </div>

            {form.uploadTags.length > 0 ? (
              <div className={CHIP_LIST}>
                {form.uploadTags.map((tag, index) => (
                  <span key={`${tag.text}-${index}`} className={`${TAG_PILL} ${getTagColorClass(tag.source)}`}>
                    {tag.text}
                    <button type="button" className="cursor-pointer border-none bg-transparent p-0 text-base leading-none text-inherit" onClick={() => form.removeUploadTag(index)}>
                      ×
                    </button>
                  </span>
                ))}
              </div>
            ) : null}
          </div>

        <label>
          <span>Video file</span>
          <input
            type="file"
            accept="video/*"
            onChange={(event) => form.selectUploadFile(event.target.files?.[0] || null)}
          />
          <span className="font-normal text-muted">Up to {Math.floor(MAX_UPLOAD_BYTES / 1048576)} MB.</span>
        </label>

        {form.uploadError ? <p className={FORM_MESSAGE_ERROR}>{form.uploadError}</p> : null}
        {form.uploadSuccess ? <p className={FORM_MESSAGE_SUCCESS}>{form.uploadSuccess}</p> : null}

        <div className={FORM_ACTIONS}>
          <button type="submit" className={PRIMARY_BTN} disabled={form.uploading}>
            {form.uploading ? 'Uploading...' : 'Upload'}
          </button>
          <button type="button" className={SECONDARY_BTN} onClick={onBack}>
            Back to Feed
          </button>
        </div>
      </form>
    </section>
  )
}

export default PostVideoPage
