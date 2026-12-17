import { vi } from 'vitest'

let srcDescriptor

// jsdom cannot read a video file. Report it unreadable at once, which the
// form treats as "no duration, no poster" and carries on.
export function installVideoStub() {
  srcDescriptor = Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype, 'src')
  Object.defineProperty(HTMLMediaElement.prototype, 'src', {
    configurable: true,
    set() { setTimeout(() => this.onerror && this.onerror()) },
    get() { return '' },
  })
  URL.createObjectURL = vi.fn(() => 'blob:test')
  URL.revokeObjectURL = vi.fn()
}

export function restoreVideoStub() {
  if (srcDescriptor) Object.defineProperty(HTMLMediaElement.prototype, 'src', srcDescriptor)
}
