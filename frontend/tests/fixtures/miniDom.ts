/**
 * Chhota fixture DOM: local HTML fixture pages ko Node test me chalane ke
 * liye. Sirf wahi selector/API subset hai jo packaged in-page code use
 * karta hai (tag, .class, #id, [attr], [attr="v"], [attr*="v" i],
 * descendant, comma groups). Ye browser nahi hai — live site NOT VERIFIED.
 */

type Attrs = Record<string, string>

let elementSeq = 0

export class MiniElement {
  tagName: string
  attributes: Attrs
  children: MiniElement[] = []
  parent: MiniElement | null = null
  ownText = ''
  offsetTop = 0
  style: Record<string, string> = {}
  disabled = false
  ownerWindow: MiniWindow | null = null
  clicked = 0
  value = ''
  checked = false
  required = false
  dispatched: string[] = []

  constructor(tagName: string, attributes: Attrs = {}) {
    this.tagName = tagName.toUpperCase()
    this.attributes = attributes
    this.offsetTop = elementSeq++ * 120
    if (attributes.style) {
      for (const part of attributes.style.split(';')) {
        const [key, value] = part.split(':').map((piece) => piece?.trim())
        if (key && value) this.style[key] = value
      }
    }
    this.disabled = 'disabled' in attributes
    this.required = 'required' in attributes
    this.checked = 'checked' in attributes
    this.value = attributes.value || ''
  }

  dispatchEvent(event: { type: string }): boolean {
    this.dispatched.push(event.type)
    return true
  }

  focus(): void { /* fixture me focus ka koi asar nahi */ }

  get textContent(): string {
    return this.ownText + this.children.map((child) => child.textContent).join(' ')
  }

  get href(): string {
    return this.attributes.href || ''
  }

  get hidden(): boolean {
    return 'hidden' in this.attributes || this.style.display === 'none'
  }

  set hidden(value: boolean) {
    if (value) this.attributes.hidden = ''
    else delete this.attributes.hidden
  }

  getAttribute(name: string): string | null {
    return name in this.attributes ? this.attributes[name] : null
  }

  hasAttribute(name: string): boolean {
    return name in this.attributes
  }

  setAttribute(name: string, value: string): void {
    this.attributes[name] = value
  }

  removeAttribute(name: string): void {
    delete this.attributes[name]
  }

  private isVisible(): boolean {
    return !this.hidden && (this.parent ? this.parent.isVisible() : true)
  }

  getClientRects(): Array<{ width: number; height: number }> {
    return this.isVisible() ? [{ width: 300, height: 40 }] : []
  }

  getBoundingClientRect(): { top: number; bottom: number; width: number; height: number } {
    const top = this.offsetTop - (this.ownerWindow?.scrollY || 0)
    return { top, bottom: top + 40, width: 300, height: 40 }
  }

  scrollIntoView(): void {
    if (this.ownerWindow) this.ownerWindow.scrollY = this.offsetTop
  }

  click(): void {
    this.clicked++
    const reveal = this.attributes['data-fixture-reveal']
    if (reveal && this.ownerWindow) {
      const target = this.ownerWindow.document.getElementById(reveal)
      if (target) target.hidden = false
      this.hidden = true
    }
  }

  closest(selector: string): MiniElement | null {
    if (matchesCompound(this, selector)) return this
    return this.parent ? this.parent.closest(selector) : null
  }

  querySelectorAll(selector: string): MiniElement[] {
    const out: MiniElement[] = []
    const walk = (node: MiniElement) => {
      for (const child of node.children) {
        if (matchesSelector(child, selector)) out.push(child)
        walk(child)
      }
    }
    walk(this)
    return out
  }

  querySelector(selector: string): MiniElement | null {
    return this.querySelectorAll(selector)[0] || null
  }
}

function matchesCompound(element: MiniElement, compound: string): boolean {
  const tokens = compound.match(/(\[[^\]]+\]|[.#]?[\w-]+|\*)/g) || []
  for (const token of tokens) {
    if (token === '*') continue
    if (token.startsWith('.')) {
      if (!(element.attributes.class || '').split(/\s+/).includes(token.slice(1))) return false
    } else if (token.startsWith('#')) {
      if (element.attributes.id !== token.slice(1)) return false
    } else if (token.startsWith('[')) {
      const match = /^\[([\w-]+)(?:(\*?=)"([^"]*)"(?:\s+i)?)?\]$/.exec(token)
      if (!match) return false
      const value = element.attributes[match[1]]
      if (value === undefined) return false
      if (match[2] === '=' && value !== match[3]) return false
      if (match[2] === '*=' && !value.toLowerCase().includes(match[3].toLowerCase())) return false
    } else if (element.tagName !== token.toUpperCase()) return false
  }
  return true
}

function matchesSelector(element: MiniElement, selector: string): boolean {
  return selector.split(',').some((group) => {
    const parts = group.trim().split(/\s+/).filter(Boolean)
    if (!parts.length || !matchesCompound(element, parts[parts.length - 1])) return false
    let ancestor = element.parent
    for (let index = parts.length - 2; index >= 0; index--) {
      while (ancestor && !matchesCompound(ancestor, parts[index])) ancestor = ancestor.parent
      if (!ancestor) return false
      ancestor = ancestor.parent
    }
    return true
  })
}

export class MiniDocument {
  root: MiniElement
  title = ''
  documentElement: MiniElement
  body: MiniElement

  constructor(root: MiniElement) {
    this.root = root
    this.documentElement = root.querySelector('html') || root
    this.body = root.querySelector('body') || root
    this.title = (root.querySelector('title')?.textContent || '').trim()
    const height = elementSeq * 120
    ;(this.documentElement as unknown as { scrollHeight: number }).scrollHeight = height
    ;(this.body as unknown as { scrollHeight: number }).scrollHeight = height
  }

  querySelectorAll(selector: string): MiniElement[] {
    return this.root.querySelectorAll(selector)
  }

  querySelector(selector: string): MiniElement | null {
    return this.root.querySelector(selector)
  }

  getElementById(id: string): MiniElement | null {
    return this.root.querySelector(`#${id}`)
  }
}

export class MiniWindow {
  document: MiniDocument
  location: { href: string; origin: string }
  scrollY = 0
  innerHeight = 600

  constructor(document: MiniDocument, href: string) {
    this.document = document
    this.location = { href, origin: new URL(href).origin }
  }

  scrollBy(_x: number, y: number): void {
    this.scrollY = Math.max(0, this.scrollY + y)
  }
}

const VOID_TAGS = new Set(['meta', 'link', 'br', 'hr', 'img', 'input'])

/** Fixture HTML parse karo (comments/script/style body ignore). */
export function parseFixture(html: string, href: string): MiniWindow {
  elementSeq = 0
  const cleaned = html.replace(/<!--[\s\S]*?-->/g, '').replace(/<script[\s\S]*?<\/script>/gi, '')
  const root = new MiniElement('root')
  const stack: MiniElement[] = [root]
  const tokenRe = /<(\/?)([a-zA-Z][\w-]*)((?:\s+[\w-]+(?:\s*=\s*"[^"]*")?)*)\s*(\/?)>|([^<]+)/g
  let match: RegExpExecArray | null
  while ((match = tokenRe.exec(cleaned))) {
    if (match[5] !== undefined) {
      const text = match[5].replace(/\s+/g, ' ').trim()
      if (text) stack[stack.length - 1].ownText += (stack[stack.length - 1].ownText ? ' ' : '') + text
      continue
    }
    const [, closing, tag, attrText, selfClose] = match
    if (closing) {
      for (let index = stack.length - 1; index > 0; index--) {
        if (stack[index].tagName === tag.toUpperCase()) { stack.length = index; break }
      }
      continue
    }
    const attributes: Attrs = {}
    for (const attr of attrText.matchAll(/([\w-]+)(?:\s*=\s*"([^"]*)")?/g)) {
      attributes[attr[1]] = attr[2] ?? ''
    }
    const element = new MiniElement(tag, attributes)
    element.parent = stack[stack.length - 1]
    stack[stack.length - 1].children.push(element)
    if (!selfClose && !VOID_TAGS.has(tag.toLowerCase())) stack.push(element)
  }
  const document = new MiniDocument(root)
  const window = new MiniWindow(document, href)
  const assign = (node: MiniElement) => {
    node.ownerWindow = window
    node.children.forEach(assign)
  }
  assign(root)
  return window
}

/** In-page functions ke liye globals lagao, kaam ke baad wapas rakho. */
export function withFixture<T>(window: MiniWindow, run: () => T): T {
  const globals = globalThis as unknown as Record<string, unknown>
  const prior = { document: globals.document, window: globals.window, location: globals.location }
  globals.document = window.document
  globals.window = window
  globals.location = window.location
  try {
    return run()
  } finally {
    globals.document = prior.document
    globals.window = prior.window
    globals.location = prior.location
  }
}
