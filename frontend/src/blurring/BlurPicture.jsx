// The draft copy with a frame around each blurred area, a time slider, and the
// box the owner draws. The page gives it a new key for each file, so it starts
// over with every one. What follows the playback lives in here, so that only
// the frames are drawn again while the video plays.
import { useEffect, useEffectEvent, useRef, useState } from 'react'
import { formatSeconds } from '../incidentHelpers'
import { GHOST_BTN } from '../ui'
import { activeAt, boxAfterKey, boxBetween, moveBox, moveCorner } from './blurAreas'

const CORNERS = ['nw', 'ne', 'sw', 'se']
// A press that moves less than this, in screen pixels, draws no new box.
const TAP = 6

const percent = (part, whole) => `${(part / whole) * 100}%`
const place = ([x1, y1, x2, y2], { width, height }) => ({
  left: percent(x1, width),
  top: percent(y1, height),
  width: percent(x2 - x1, width),
  height: percent(y2 - y1, height),
})

// The moment on the screen. At the very end the last picture still shows, so
// an area that lasts to the end counts there too.
const shownTime = (video) =>
  Math.max(0, Number.isFinite(video.duration) ? Math.min(video.currentTime, video.duration - 0.01) : video.currentTime)

function Frames({ videoRef, areas, marked, size }) {
  const [time, setTime] = useState(0)

  useEffect(() => {
    const video = videoRef.current
    if (!video) return undefined
    let request = 0
    const show = () => setTime(shownTime(video))
    // timeupdate comes about four times a second, too slow for pieces of 0.2 s.
    const follow = () => {
      show()
      request = window.requestAnimationFrame(follow)
    }
    const start = () => {
      window.cancelAnimationFrame(request)
      follow()
    }
    const stop = () => {
      window.cancelAnimationFrame(request)
      show()
    }
    const listeners = { play: start, pause: stop, ended: stop, seeked: show, timeupdate: show, loadedmetadata: show }
    Object.entries(listeners).forEach(([name, listener]) => video.addEventListener(name, listener))
    return () => {
      window.cancelAnimationFrame(request)
      Object.entries(listeners).forEach(([name, listener]) => video.removeEventListener(name, listener))
    }
  }, [videoRef])

  return (
    <div className="pointer-events-none absolute inset-0 overflow-hidden" data-testid="frames">
      {activeAt(areas, time).map((area, i) => (
        <div
          key={i}
          data-testid="frame"
          style={place(area.box, size)}
          className={`absolute shadow-[0_0_0_1px_rgba(0,0,0,0.8)] ${
            marked.includes(area) ? 'border-4 border-red-500' : 'border-2 border-amber-300'}`}
        />
      ))}
    </div>
  )
}

// Where the 44 px square around a corner goes: outside the box, so that a
// small box can still be moved, but never outside the picture.
const handlePlace = (corner, [x1, y1, x2, y2], { width, height }) => ({
  left: corner.endsWith('w')
    ? `clamp(0px, calc(${percent(x1, width)} - 44px), calc(100% - 44px))`
    : `clamp(0px, ${percent(x2, width)}, calc(100% - 44px))`,
  top: corner.startsWith('n')
    ? `clamp(0px, calc(${percent(y1, height)} - 44px), calc(100% - 44px))`
    : `clamp(0px, ${percent(y2, height)}, calc(100% - 44px))`,
})

function DrawLayer({ box, size, onBox }) {
  const boxRef = useRef(null)
  const dragRef = useRef(null)

  // The box takes the focus, so the arrow keys work at once.
  useEffect(() => {
    boxRef.current?.focus()
  }, [])

  const startDrag = (event) => {
    if (dragRef.current || event.button > 0) return
    const layer = event.currentTarget
    const rect = layer.getBoundingClientRect()
    if (!rect.width || !rect.height) return
    layer.setPointerCapture?.(event.pointerId)
    dragRef.current = {
      pointer: event.pointerId,
      grip: event.target.closest('[data-grip]')?.dataset.grip || 'draw',
      x: event.clientX,
      y: event.clientY,
      rect,
      box,
      moved: false,
    }
    boxRef.current?.focus({ preventScroll: true })
  }

  const drag = (event) => {
    const start = dragRef.current
    if (!start || event.pointerId !== start.pointer) return
    const x = event.clientX - start.x
    const y = event.clientY - start.y
    if (!start.moved && Math.hypot(x, y) < TAP) return
    start.moved = true
    const dx = (x / start.rect.width) * size.width
    const dy = (y / start.rect.height) * size.height
    if (start.grip === 'draw') {
      const from = [
        ((start.x - start.rect.left) / start.rect.width) * size.width,
        ((start.y - start.rect.top) / start.rect.height) * size.height,
      ]
      onBox(boxBetween(from, [from[0] + dx, from[1] + dy], size))
    } else if (start.grip === 'move') {
      onBox(moveBox(start.box, dx, dy, size))
    } else {
      onBox(moveCorner(start.box, start.grip, dx, dy, size))
    }
  }

  const endDrag = (event) => {
    if (event.pointerId === dragRef.current?.pointer) dragRef.current = null
  }

  // The system took the finger over, for example for a gesture of its own.
  const cancelDrag = (event) => {
    if (event.pointerId !== dragRef.current?.pointer) return
    onBox(dragRef.current.box)
    dragRef.current = null
  }

  const pressKey = (event) => {
    if (event.ctrlKey || event.altKey || event.metaKey) return
    const next = boxAfterKey(box, event.key, event.shiftKey, size)
    if (!next) return
    event.preventDefault()
    onBox(next)
  }

  return (
    <div
      data-testid="draw-layer"
      className="absolute inset-0 cursor-crosshair touch-none select-none"
      onPointerDown={startDrag}
      onPointerMove={drag}
      onPointerUp={endDrag}
      onPointerCancel={cancelDrag}
      // Otherwise the press takes the focus away from the box again.
      onMouseDown={(event) => event.preventDefault()}
    >
      <div
        ref={boxRef}
        tabIndex={0}
        role="application"
        aria-label="New blurred area"
        aria-describedby="blur-box-help"
        data-grip="move"
        style={place(box, size)}
        onKeyDown={pressKey}
        className={'absolute cursor-move border-2 border-dashed border-white bg-brand/40 ' +
          'shadow-[0_0_0_2px_rgba(0,0,0,0.8)] focus:outline-4 focus:outline-offset-2 focus:outline-amber-300'}
      />
      {CORNERS.map((corner) => (
        <div key={corner}>
          <div
            data-grip={corner}
            style={handlePlace(corner, box, size)}
            className={`absolute size-11 ${corner === 'nw' || corner === 'se' ? 'cursor-nwse-resize' : 'cursor-nesw-resize'}`}
          />
          <div
            style={{
              left: percent(corner.endsWith('w') ? box[0] : box[2], size.width),
              top: percent(corner.startsWith('n') ? box[1] : box[3], size.height),
            }}
            className="pointer-events-none absolute -ml-2 -mt-2 size-4 rounded-full border-2 border-black bg-white"
          />
        </div>
      ))}
    </div>
  )
}

// `size` is the picture the areas were measured in, or null when none are
// stored; then the video's own size counts, which onSize tells the page.
export function BlurPicture({ src, videoRef, startAt, size, areas, marked, box, onBox, onSize, onMoment, onError }) {
  const [own, setOwn] = useState(null)
  const [clock, setClock] = useState({ time: 0, duration: 0 })
  const measured = size || own
  const shape = own || size || { width: 16, height: 9 }

  const readClock = (video) =>
    setClock({ time: video.currentTime, duration: Number.isFinite(video.duration) ? video.duration : 0 })

  const tellMoment = (video) => onMoment({ time: shownTime(video), playing: !video.paused })

  const handleMetadata = (event) => {
    const video = event.currentTarget
    if (video.videoWidth && video.videoHeight) {
      const found = { width: video.videoWidth, height: video.videoHeight }
      setOwn(found)
      onSize(found)
    }
    // Another file of the same clip goes on where the last one was.
    if (startAt > 0 && !video.currentTime) video.currentTime = startAt
    readClock(video)
    tellMoment(video)
  }

  const seek = (seconds) => {
    const video = videoRef.current
    if (!video) return
    video.currentTime = Math.min(Math.max(0, seconds), clock.duration || 0)
    readClock(video)
  }

  // Nothing plays under the box while it is being drawn.
  const adding = Boolean(box)
  const pauseVideo = useEffectEvent(() => videoRef.current?.pause())
  useEffect(() => {
    if (adding) pauseVideo()
  }, [adding])

  return (
    <div>
      <div
        className="relative mx-auto w-full"
        style={{ aspectRatio: `${shape.width} / ${shape.height}`, maxWidth: `calc(72vh * ${shape.width / shape.height})` }}
      >
        <video
          ref={videoRef}
          src={src}
          aria-label="The copy of your video"
          // No round corners: they would hide a part of the picture.
          className="size-full bg-black"
          controls={!adding}
          controlsList="nofullscreen"
          disablePictureInPicture
          playsInline
          preload="auto"
          onLoadedMetadata={handleMetadata}
          onDurationChange={(event) => readClock(event.currentTarget)}
          onTimeUpdate={(event) => readClock(event.currentTarget)}
          onPlay={(event) => tellMoment(event.currentTarget)}
          onPause={(event) => tellMoment(event.currentTarget)}
          onSeeked={(event) => tellMoment(event.currentTarget)}
          onError={onError}
        />
        {measured ? <Frames videoRef={videoRef} areas={areas} marked={marked} size={measured} /> : null}
        {adding && measured ? <DrawLayer box={box} size={measured} onBox={onBox} /> : null}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <input
          type="range"
          aria-label="Time in the video"
          aria-valuetext={formatSeconds(clock.time)}
          min="0"
          // Rounded up, so that the slider reaches the very end.
          max={Math.ceil(clock.duration * 10) / 10}
          step="0.1"
          value={clock.time}
          disabled={!clock.duration}
          onChange={(event) => seek(Number(event.target.value))}
          className="h-11 min-w-0 flex-[1_1_220px] cursor-pointer accent-brand"
        />
        <span className="font-mono text-[0.86rem] text-ink">
          {formatSeconds(clock.time)} / {formatSeconds(clock.duration)}
        </span>
        <button type="button" className={GHOST_BTN} disabled={!clock.duration} onClick={() => seek(clock.time - 0.1)}>
          Back 0.1 s
        </button>
        <button type="button" className={GHOST_BTN} disabled={!clock.duration} onClick={() => seek(clock.time + 0.1)}>
          Forward 0.1 s
        </button>
      </div>
    </div>
  )
}
