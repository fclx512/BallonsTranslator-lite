import QtQuick

// Pure rich-text / text helpers shared by the right-panel rail popups.
// Mirrors the legacy semantic HTML conventions understood by
// ui_qml/block_text_renderer.py (ruby, text-emphasis-*, -webkit-text-stroke,
// text-shadow).  All mutations operate on rich_text HTML so the QML canvas
// renderer consumes them directly; plain text transforms clear rich_text via
// MainWindow.setSelectedTranslationText (which is undoable).
QtObject {
    id: ops

    readonly property var skipTextTags: ({
        "head": true, "style": true, "title": true, "script": true,
        "rt": true, "rp": true
    })
    readonly property var voidTags: ({
        "br": true, "img": true, "hr": true, "input": true, "meta": true,
        "link": true, "area": true, "base": true, "col": true, "embed": true,
        "param": true, "source": true, "track": true, "wbr": true
    })
    readonly property var structuralTags: ({
        "html": true, "body": true, "head": true, "p": true, "div": true,
        "li": true, "ul": true, "ol": true, "h1": true, "h2": true, "h3": true,
        "h4": true, "h5": true, "h6": true, "blockquote": true, "pre": true,
        "table": true, "tbody": true, "thead": true, "tr": true, "td": true,
        "th": true
    })
    readonly property var blockBreakTags: ({
        "p": true, "div": true, "li": true, "h1": true, "h2": true, "h3": true,
        "h4": true, "h5": true, "h6": true, "blockquote": true, "pre": true
    })
    readonly property var emphasisStyles: [
        "none", "filled dot", "open dot", "filled circle", "open circle",
        "filled double-circle", "open double-circle", "filled triangle",
        "open triangle", "filled sesame", "open sesame"
    ]
    readonly property var emphasisPositions: [
        "over right", "under right", "over left", "under left"
    ]
    readonly property var emphasisGlyphs: ({
        "filled dot": "\u2022",
        "open dot": "\u25e6",
        "filled circle": "\u25cf",
        "open circle": "\u25cb",
        "filled double-circle": "\u25c9",
        "open double-circle": "\u25ce",
        "filled triangle": "\u25b2",
        "open triangle": "\u25b3",
        "filled sesame": "\ufe45",
        "open sesame": "\ufe46"
    })

    // ── escaping / entities ───────────────────────────────────────────

    function escapeHtml(text) {
        var value = String(text === null || text === undefined ? "" : text)
        return value
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
    }

    function escapeAttr(text) {
        return escapeHtml(text).replace(/'/g, "&#39;")
    }

    function decodeEntities(text) {
        var value = String(text === null || text === undefined ? "" : text)
        return value.replace(/&(#x?[0-9a-fA-F]+|[a-zA-Z]+);/g, function(match, body) {
            if (body.charAt(0) === "#") {
                var hex = body.charAt(1) === "x" || body.charAt(1) === "X"
                var num = parseInt(body.slice(hex ? 2 : 1), hex ? 16 : 10)
                if (!isNaN(num) && num >= 0 && num <= 0x10ffff)
                    return String.fromCodePoint(num)
                return match
            }
            var named = {
                "amp": "&", "lt": "<", "gt": ">", "quot": "\"",
                "apos": "'", "nbsp": "\u00a0"
            }
            return named[body.toLowerCase()] !== undefined
                ? named[body.toLowerCase()] : match
        })
    }

    function textNode(text) {
        return { "type": "text", "raw": escapeHtml(text) }
    }

    function makeElement(tag, attrsText, children) {
        return {
            "type": "element",
            "tag": String(tag).toLowerCase(),
            "rawOpen": "<" + tag + (attrsText ? " " + attrsText : "") + ">",
            "rawClose": "</" + tag + ">",
            "selfClosing": false,
            "children": children || []
        }
    }

    function cloneNode(node) {
        if (node.type === "element") {
            return {
                "type": "element",
                "tag": node.tag,
                "rawOpen": node.rawOpen,
                "rawClose": node.rawClose,
                "selfClosing": node.selfClosing,
                "children": node.children
            }
        }
        if (node.type === "root") return { "type": "root", "children": node.children }
        return node
    }

    // ── tiny HTML tree parser/serializer ──────────────────────────────

    function tokenizeHtml(html) {
        var tokens = []
        var source = String(html === null || html === undefined ? "" : html)
        var i = 0
        var n = source.length
        while (i < n) {
            var lt = source.indexOf("<", i)
            if (lt < 0) {
                tokens.push({ "type": "text", "raw": source.slice(i) })
                break
            }
            if (lt > i)
                tokens.push({ "type": "text", "raw": source.slice(i, lt) })
            if (source.indexOf("<!--", lt) === lt) {
                var commentEnd = source.indexOf("-->", lt + 4)
                var commentEndPos = commentEnd < 0 ? n : commentEnd + 3
                tokens.push({ "type": "raw", "raw": source.slice(lt, commentEndPos) })
                i = commentEndPos
                continue
            }
            if (source.charAt(lt + 1) === "!" || source.charAt(lt + 1) === "?") {
                var declEnd = source.indexOf(">", lt + 2)
                var declEndPos = declEnd < 0 ? n : declEnd + 1
                tokens.push({ "type": "raw", "raw": source.slice(lt, declEndPos) })
                i = declEndPos
                continue
            }
            var j = lt + 1
            var quote = ""
            while (j < n) {
                var ch = source.charAt(j)
                if (quote.length > 0) {
                    if (ch === quote) quote = ""
                } else if (ch === "\"" || ch === "'") {
                    quote = ch
                } else if (ch === ">") {
                    break
                }
                j += 1
            }
            if (j >= n) {
                tokens.push({ "type": "text", "raw": source.slice(lt) })
                break
            }
            var raw = source.slice(lt, j + 1)
            var inner = raw.slice(1, -1).trim()
            if (inner.charAt(0) === "/") {
                tokens.push({
                    "type": "closetag", "raw": raw,
                    "name": inner.slice(1).trim().toLowerCase()
                })
            } else {
                var selfClosing = inner.charAt(inner.length - 1) === "/"
                var nameMatch = inner.match(/^[^\s\/>]+/)
                var name = nameMatch ? nameMatch[0].toLowerCase() : ""
                tokens.push({
                    "type": "opentag", "raw": raw, "name": name,
                    "selfClosing": selfClosing
                })
            }
            i = j + 1
        }
        return tokens
    }

    function parseHtml(html) {
        var root = { "type": "root", "children": [] }
        var stack = [root]
        var tokens = tokenizeHtml(html)
        for (var t = 0; t < tokens.length; ++t) {
            var token = tokens[t]
            if (token.type === "text") {
                stack[stack.length - 1].children.push({
                    "type": "text", "raw": token.raw
                })
            } else if (token.type === "raw") {
                stack[stack.length - 1].children.push({
                    "type": "raw", "raw": token.raw
                })
            } else if (token.type === "opentag") {
                var node = {
                    "type": "element",
                    "tag": token.name,
                    "rawOpen": token.raw,
                    "rawClose": "</" + token.name + ">",
                    "selfClosing": token.selfClosing || !!voidTags[token.name],
                    "children": []
                }
                stack[stack.length - 1].children.push(node)
                if (!node.selfClosing) stack.push(node)
            } else if (token.type === "closetag") {
                for (var s = stack.length - 1; s > 0; --s) {
                    if (stack[s].tag === token.name) {
                        stack[s].rawClose = token.raw
                        stack.length = s
                        break
                    }
                }
            }
        }
        return root
    }

    function serializeNode(node) {
        if (node.type === "text" || node.type === "raw")
            return node.raw
        if (node.type === "root") {
            var rootParts = []
            for (var r = 0; r < node.children.length; ++r)
                rootParts.push(serializeNode(node.children[r]))
            return rootParts.join("")
        }
        if (node.type === "element") {
            if (node.selfClosing) return node.rawOpen
            var parts = [node.rawOpen]
            for (var c = 0; c < node.children.length; ++c)
                parts.push(serializeNode(node.children[c]))
            parts.push(node.rawClose || ("</" + node.tag + ">"))
            return parts.join("")
        }
        return ""
    }

    // ── attributes / style declarations ───────────────────────────────

    function getAttribute(rawOpen, name) {
        if (!rawOpen) return ""
        var re = new RegExp("(?:^|\\s)" + name + "\\s*=\\s*(\"([^\"]*)\"|'([^']*)'|([^\\s>]+))", "i")
        var m = rawOpen.match(re)
        if (!m) return ""
        var value = m[2] !== undefined ? m[2] : (m[3] !== undefined ? m[3] : m[4])
        return decodeEntities(value)
    }

    function hasAttribute(rawOpen, name) {
        if (!rawOpen) return false
        var re = new RegExp("(?:^|\\s)" + name + "(?:\\s*=|[\\s/>])", "i")
        return re.test(rawOpen)
    }

    function setAttribute(rawOpen, name, value) {
        var re = new RegExp("(?:^|\\s)" + name + "\\s*=\\s*(\"[^\"]*\"|'[^']*'|[^\\s>]+)", "i")
        var m = rawOpen.match(re)
        var replacement = name + '="' + escapeAttr(value) + '"'
        if (m) {
            var idx = rawOpen.indexOf(m[0])
            return rawOpen.slice(0, idx) + " " + replacement
                + rawOpen.slice(idx + m[0].length)
        }
        var close = rawOpen.lastIndexOf(">")
        if (close < 0) return rawOpen
        var before = rawOpen.slice(0, close).replace(/\s*\/\s*$/, "")
        var tail = rawOpen.slice(close)
        return before + " " + replacement + tail
    }

    function removeAttribute(rawOpen, name) {
        if (!rawOpen) return rawOpen
        var re = new RegExp("\\s*" + name + "\\s*=\\s*(\"[^\"]*\"|'[^']*'|[^\\s>]+)", "i")
        return rawOpen.replace(re, "")
    }

    function hasMeaningfulAttributes(rawOpen) {
        if (!rawOpen) return false
        var inner = rawOpen.replace(/^<\s*[^\s>]+/, "").replace(/\/?>$/, "").trim()
        return inner.length > 0
    }

    function styleDeclarations(style) {
        var out = []
        var source = String(style || "")
        var parts = source.split(";")
        for (var i = 0; i < parts.length; ++i) {
            var part = parts[i].trim()
            if (!part) continue
            var colon = part.indexOf(":")
            if (colon <= 0) continue
            out.push({
                "key": part.slice(0, colon).trim().toLowerCase(),
                "value": part.slice(colon + 1).trim(),
                "raw": part
            })
        }
        return out
    }

    function removeStyleDeclarations(style, predicate) {
        var decls = styleDeclarations(style)
        var kept = []
        for (var i = 0; i < decls.length; ++i) {
            if (!predicate(decls[i].key)) kept.push(decls[i].raw)
        }
        return kept.join("; ")
    }

    function isEmphasisKey(key) {
        return key === "text-emphasis-style"
            || key === "text-emphasis-position"
            || key === "text-emphasis"
    }

    function isCombineKey(key) {
        return key === "text-combine-upright"
    }

    function isStrokeKey(key) {
        return key === "-webkit-text-stroke"
            || key === "text-stroke"
            || key === "-webkit-text-stroke-width"
            || key === "-webkit-text-stroke-color"
    }

    function isShadowKey(key) {
        return key === "text-shadow"
    }

    function isEffectKey(key) {
        return isStrokeKey(key) || isShadowKey(key)
    }

    function hasDeclarationKind(html, kind) {
        if (!html) return false
        var root = parseHtml(html)
        var found = false
        function visit(node) {
            if (found || node.type === "text" || node.type === "raw") return
            if (node.type === "root") {
                for (var i = 0; i < node.children.length; ++i) visit(node.children[i])
                return
            }
            if (node.type !== "element") return
            if (kind === "ruby") {
                if (node.tag === "ruby" || hasAttribute(node.rawOpen, "data-btrans-runtime-ruby-id")) {
                    found = true
                    return
                }
            }
            var style = getAttribute(node.rawOpen, "style")
            if (style) {
                var decls = styleDeclarations(style)
                for (var d = 0; d < decls.length; ++d) {
                    if (kind === "emphasis" && isEmphasisKey(decls[d].key)) found = true
                    else if (kind === "stroke" && isStrokeKey(decls[d].key)) found = true
                    else if (kind === "shadow" && isShadowKey(decls[d].key)) found = true
                }
            }
            for (var c = 0; c < node.children.length; ++c) visit(node.children[c])
        }
        visit(root)
        return found
    }

    // ── plain text extraction / wrapping ──────────────────────────────

    function extractVisible(node, parts) {
        if (node.type === "text") {
            parts.push(decodeEntities(node.raw))
            return
        }
        if (node.type === "raw") return
        if (node.type === "root") {
            for (var r = 0; r < node.children.length; ++r)
                extractVisible(node.children[r], parts)
            return
        }
        if (node.type !== "element") return
        var tag = node.tag
        if (skipTextTags[tag]) return
        if (tag === "br") {
            parts.push("\n")
            return
        }
        var isBlock = !!blockBreakTags[tag]
        if (isBlock && parts.length > 0) {
            var prior = parts.join("")
            if (prior.length > 0 && prior.charAt(prior.length - 1) !== "\n")
                parts.push("\n")
        }
        for (var c = 0; c < node.children.length; ++c)
            extractVisible(node.children[c], parts)
        if (isBlock && parts.length > 0) {
            var after = parts.join("")
            if (after.length > 0 && after.charAt(after.length - 1) !== "\n")
                parts.push("\n")
        }
    }

    function nodeVisibleText(node) {
        var parts = []
        extractVisible(node, parts)
        return parts.join("")
    }

    function plainTextFromHtml(html) {
        var text = nodeVisibleText(parseHtml(html))
        // Document-level wrappers add one trailing break; it is not content.
        return text.replace(/\n+$/, "")
    }

    function htmlFromPlain(text) {
        var source = String(text === null || text === undefined ? "" : text)
            .replace(/\r\n/g, "\n").replace(/\r/g, "\n")
        return escapeHtml(source).replace(/\n/g, "<br />")
    }

    function rootForHtml(html, translation) {
        var markup = String(html || "")
        var plain = String(translation === null || translation === undefined ? "" : translation)
        if (markup.length > 0) {
            var parsed = parseHtml(markup)
            if (plainTextFromHtml(markup) === plain)
                return parsed
        }
        return parseHtml(htmlFromPlain(plain))
    }

    function wrapChildren(children, start, end, factory) {
        var result = []
        var offset = 0
        for (var i = 0; i < children.length; ++i) {
            var child = children[i]
            var len = nodeVisibleText(child).length
            var cs = offset
            var ce = offset + len
            if (len <= 0 || ce <= start || cs >= end) {
                result.push(child)
            } else {
                var localStart = Math.max(start, cs) - cs
                var localEnd = Math.min(end, ce) - cs
                var wrapped = wrapNode(child, localStart, localEnd, factory)
                for (var w = 0; w < wrapped.length; ++w)
                    result.push(wrapped[w])
            }
            offset = ce
        }
        return result
    }

    function wrapNode(node, start, end, factory) {
        if (start >= end) return [node]
        if (node.type === "text") {
            var value = decodeEntities(node.raw)
            var before = value.slice(0, start)
            var mid = value.slice(start, end)
            var after = value.slice(end)
            var result = []
            if (before.length > 0) result.push(textNode(before))
            if (mid.length > 0) result.push(factory([textNode(mid)]))
            if (after.length > 0) result.push(textNode(after))
            return result
        }
        if (node.type === "raw") return [node]
        if (node.type === "root")
            return wrapChildren(node.children, start, end, factory)
        if (node.type !== "element") return [node]
        if (skipTextTags[node.tag] || node.tag === "br" || node.selfClosing)
            return [node]
        var total = nodeVisibleText(node).length
        if (total <= 0) return [node]
        if (start <= 0 && end >= total && !structuralTags[node.tag])
            return [factory([node])]
        var children = wrapChildren(node.children, start, end, factory)
        var clone = cloneNode(node)
        clone.children = children
        return [clone]
    }

    function wrapRange(root, start, end, factory) {
        return { "type": "root", "children": wrapNode(root, start, end, factory) }
    }

    function replaceRangeNodes(node, start, end, replacement) {
        var state = { "cursor": 0, "start": start, "end": end, "inserted": false }

        function walk(current) {
            var result = []
            if (current.type === "text") {
                var text = decodeEntities(current.raw)
                var ts = state.cursor
                var te = ts + text.length
                if (te <= state.start || ts >= state.end) {
                    state.cursor = te
                    return [current]
                }
                var from = Math.max(state.start, ts) - ts
                var to = Math.min(state.end, te) - ts
                var before = text.slice(0, from)
                var after = text.slice(to)
                if (before.length > 0) result.push(textNode(before))
                if (!state.inserted) {
                    result.push(replacement)
                    state.inserted = true
                }
                if (after.length > 0) result.push(textNode(after))
                state.cursor = te
                return result
            }
            if (current.type === "raw") return [current]
            if (current.type === "root") {
                var rootChildren = []
                for (var rc = 0; rc < current.children.length; ++rc) {
                    var walkedRoot = walk(current.children[rc])
                    for (var rw = 0; rw < walkedRoot.length; ++rw)
                        rootChildren.push(walkedRoot[rw])
                }
                return rootChildren
            }
            if (current.type !== "element") return [current]
            if (skipTextTags[current.tag] || current.selfClosing || current.tag === "br") {
                state.cursor += nodeVisibleText(current).length
                return [current]
            }
            var total = nodeVisibleText(current).length
            var cs = state.cursor
            var ce = cs + total
            if (total > 0 && cs >= state.start && ce <= state.end && !structuralTags[current.tag]) {
                state.cursor = ce
                if (!state.inserted) {
                    state.inserted = true
                    return [replacement]
                }
                return []
            }
            var children = []
            for (var c = 0; c < current.children.length; ++c) {
                var walked = walk(current.children[c])
                for (var w = 0; w < walked.length; ++w)
                    children.push(walked[w])
            }
            var clone = cloneNode(current)
            clone.children = children
            return [clone]
        }

        var nodes = walk(node)
        return { "type": "root", "children": nodes }
    }

    // ── style / annotation operations ─────────────────────────────────

    function normalizeRange(root, start, end, wholeBlock) {
        var total = nodeVisibleText(root).length
        var s = Number(start)
        var e = Number(end)
        if (wholeBlock || !isFinite(s) || !isFinite(e) || s < 0 || e <= s) {
            return [0, total]
        }
        if (s > total) s = total
        if (e > total) e = total
        return [s, e]
    }

    function applyStyleSpan(html, translation, start, end, styleText, wholeBlock) {
        var plain = String(translation === null || translation === undefined ? "" : translation)
        if (!plain) return { "ok": false, "message": "No text to style", "html": html }
        var root = rootForHtml(html, plain)
        var range = normalizeRange(root, start, end, wholeBlock)
        if (range[1] <= range[0])
            return { "ok": false, "message": "No text to style", "html": html }
        var style = String(styleText || "").trim()
        if (!style)
            return { "ok": false, "message": "Empty style", "html": html }
        var factory = function(inner) {
            return makeElement("span", 'style="' + escapeAttr(style) + '"', inner)
        }
        var nextRoot = wrapRange(root, range[0], range[1], factory)
        return { "ok": true, "message": "", "html": serializeNode(nextRoot) }
    }

    function stripStyleKind(html, predicate) {
        if (!html) return ""
        var root = parseHtml(html)

        function walk(current) {
            if (current.type === "text" || current.type === "raw") return [current]
            if (current.type === "root") {
                var out = []
                for (var r = 0; r < current.children.length; ++r) {
                    var walked = walk(current.children[r])
                    for (var w = 0; w < walked.length; ++w) out.push(walked[w])
                }
                return out
            }
            if (current.type !== "element") return [current]
            var children = []
            for (var c = 0; c < current.children.length; ++c) {
                var childWalked = walk(current.children[c])
                for (var cw = 0; cw < childWalked.length; ++cw)
                    children.push(childWalked[cw])
            }
            var style = getAttribute(current.rawOpen, "style")
            if (style) {
                var nextStyle = removeStyleDeclarations(style, predicate)
                if (nextStyle !== style) {
                    var rawOpen = nextStyle.length > 0
                        ? setAttribute(current.rawOpen, "style", nextStyle)
                        : removeAttribute(current.rawOpen, "style")
                    if (!hasMeaningfulAttributes(rawOpen)) return children
                    var clone = cloneNode(current)
                    clone.rawOpen = rawOpen
                    clone.children = children
                    return [clone]
                }
            }
            var unchanged = cloneNode(current)
            unchanged.children = children
            return [unchanged]
        }

        return serializeNode({ "type": "root", "children": walk(root) })
    }

    function removeEmphasis(html) {
        return stripStyleKind(html, isEmphasisKey)
    }

    function removeTcy(html) {
        return stripStyleKind(html, isCombineKey)
    }

    function applyTcy(html, translation, start, end, wholeBlock, enabled) {
        if (!enabled)
            return { "ok": true, "message": "", "html": removeTcy(html) }
        var base = removeTcy(html)
        return applyStyleSpan(
            base,
            translation,
            start,
            end,
            "text-combine-upright: all",
            wholeBlock
        )
    }

    function removeEffectStyles(html, which) {
        if (which === "stroke") return stripStyleKind(html, isStrokeKey)
        if (which === "shadow") return stripStyleKind(html, isShadowKey)
        return stripStyleKind(html, isEffectKey)
    }

    function removeRuby(html) {
        if (!html) return ""
        var root = parseHtml(html)
        var runtimeAttrs = [
            "data-btrans-runtime-ruby-id", "data-btrans-runtime-ruby-unit-id",
            "data-btrans-runtime-ruby-type", "data-btrans-runtime-ruby-text",
            "data-btrans-runtime-ruby-position"
        ]

        function walk(current) {
            if (current.type === "text" || current.type === "raw") return [current]
            if (current.type === "root") {
                var out = []
                for (var r = 0; r < current.children.length; ++r) {
                    var walked = walk(current.children[r])
                    for (var w = 0; w < walked.length; ++w) out.push(walked[w])
                }
                return out
            }
            if (current.type !== "element") return [current]
            if (current.tag === "rt" || current.tag === "rp") return []
            if (current.tag === "ruby") {
                var base = []
                for (var u = 0; u < current.children.length; ++u) {
                    var child = current.children[u]
                    if (child.type === "element" && (child.tag === "rt" || child.tag === "rp"))
                        continue
                    var stripped = walk(child)
                    for (var sw = 0; sw < stripped.length; ++sw) {
                        var piece = stripped[sw]
                        if (piece.type === "element" && piece.tag === "span"
                                && !hasMeaningfulAttributes(piece.rawOpen)) {
                            for (var pw = 0; pw < piece.children.length; ++pw)
                                base.push(piece.children[pw])
                        } else {
                            base.push(piece)
                        }
                    }
                }
                return base
            }
            var children = []
            for (var c = 0; c < current.children.length; ++c) {
                var childWalked = walk(current.children[c])
                for (var cw = 0; cw < childWalked.length; ++cw)
                    children.push(childWalked[cw])
            }
            var rawOpen = current.rawOpen
            var changed = false
            for (var a = 0; a < runtimeAttrs.length; ++a) {
                if (hasAttribute(rawOpen, runtimeAttrs[a])) {
                    rawOpen = removeAttribute(rawOpen, runtimeAttrs[a])
                    changed = true
                }
            }
            if (changed) {
                if (!hasMeaningfulAttributes(rawOpen)) return children
                var cleaned = cloneNode(current)
                cleaned.rawOpen = rawOpen
                cleaned.children = children
                return [cleaned]
            }
            var clone = cloneNode(current)
            clone.children = children
            return [clone]
        }

        return serializeNode({ "type": "root", "children": walk(root) })
    }

    function splitGraphemes(text) {
        var source = String(text || "")
        var out = []
        var i = 0
        while (i < source.length) {
            var code = source.charCodeAt(i)
            var next = i + 1
            if (code >= 0xd800 && code <= 0xdbff && next < source.length) {
                var low = source.charCodeAt(next)
                if (low >= 0xdc00 && low <= 0xdfff) next += 1
            }
            while (next < source.length) {
                var c = source.charCodeAt(next)
                if ((c >= 0x0300 && c <= 0x036f)
                        || (c >= 0xfe00 && c <= 0xfe0f)
                        || c === 0x200d) {
                    next += (c === 0x200d && next + 1 < source.length) ? 2 : 1
                } else {
                    break
                }
            }
            out.push(source.slice(i, next))
            i = next
        }
        return out
    }

    function buildRubyNode(baseText, readings, graphemes, rubyType, position, readingText) {
        var merge = rubyType === "mono" ? "separate" : "merge"
        var style = "ruby-position: " + position
            + "; ruby-align: space-around; ruby-merge: " + merge
            + "; ruby-overhang: none;"
        var children = []
        if (rubyType === "mono") {
            for (var i = 0; i < graphemes.length; ++i) {
                children.push(makeElement("span", "", [textNode(graphemes[i])]))
                children.push(makeElement("rt", "", [textNode(readings[i] || "")]))
            }
        } else {
            children.push(makeElement("span", "", [textNode(baseText)]))
            children.push(makeElement("rt", "", [textNode(readingText)]))
        }
        return makeElement("ruby", 'style="' + escapeAttr(style) + '"', children)
    }

    function applyRuby(html, translation, selectionStart, selectionEnd,
                       baseText, readingRaw, rubyType, position) {
        var plain = String(translation === null || translation === undefined ? "" : translation)
        if (!plain) return { "ok": false, "message": "Select a text block first", "html": html }
        var base = String(baseText === null || baseText === undefined ? "" : baseText)
        var selStart = Number(selectionStart)
        var selEnd = Number(selectionEnd)
        var start = -1
        var end = -1
        if (base.length > 0) {
            if (isFinite(selStart) && isFinite(selEnd) && selStart >= 0
                    && selEnd > selStart && selEnd <= plain.length
                    && plain.slice(selStart, selEnd) === base) {
                start = selStart
                end = selEnd
            } else {
                start = plain.indexOf(base)
                if (start < 0)
                    return { "ok": false, "message": "Base text not found in translation", "html": html }
                end = start + base.length
            }
        } else if (isFinite(selStart) && isFinite(selEnd) && selStart >= 0
                   && selEnd > selStart && selEnd <= plain.length) {
            start = selStart
            end = selEnd
            base = plain.slice(start, end)
        } else {
            start = 0
            end = plain.length
            base = plain
        }
        if (base.length <= 0)
            return { "ok": false, "message": "Base text cannot be empty", "html": html }
        if (base.indexOf("\n") >= 0 || base.indexOf("\r") >= 0)
            return { "ok": false, "message": "Ruby base text cannot contain line breaks", "html": html }
        var reading = String(readingRaw === null || readingRaw === undefined ? "" : readingRaw).trim()
        if (!reading)
            return { "ok": false, "message": "Ruby text cannot be empty", "html": html }
        if (rubyType !== "mono") rubyType = "group"
        if (position !== "under") position = "over"
        var graphemes = splitGraphemes(base)
        var readings = reading.split(/\s+/)
        if (rubyType === "mono" && readings.length !== graphemes.length) {
            return {
                "ok": false,
                "message": "Mono Ruby needs one whitespace-separated reading per base grapheme",
                "html": html
            }
        }
        var root = rootForHtml(html, plain)
        var node = buildRubyNode(base, readings, graphemes, rubyType, position, reading)
        var nextRoot = replaceRangeNodes(root, start, end, node)
        if (!nextRoot.children) return { "ok": false, "message": "Could not apply Ruby", "html": html }
        return { "ok": true, "message": "", "html": serializeNode(nextRoot) }
    }

    function applyEmphasis(html, translation, selectionStart, selectionEnd,
                           style, position, wholeBlock) {
        if (style === "none" || !style)
            return { "ok": true, "message": "", "html": removeEmphasis(html) }
        if (emphasisStyles.indexOf(style) < 0) style = "filled dot"
        if (emphasisPositions.indexOf(position) < 0) position = "over right"
        var styleText = "text-emphasis-style: " + style
            + "; text-emphasis-position: " + position + ";"
        return applyStyleSpan(html, translation, selectionStart, selectionEnd,
                              styleText, wholeBlock)
    }

    // ── plain text transforms ─────────────────────────────────────────

    function convertSymbols(text) {
        var source = String(text === null || text === undefined ? "" : text)
        var pairs = [
            ["！！", "\u203c"], ["!!", "\u203c"],
            ["！？", "\u2049"], ["？！", "\u2049"],
            ["!?", "\u2049"], ["?!", "\u2049"]
        ]
        var out = []
        var i = 0
        while (i < source.length) {
            var matched = false
            for (var p = 0; p < pairs.length; ++p) {
                var pattern = pairs[p][0]
                if (source.substr(i, pattern.length) === pattern) {
                    out.push(pairs[p][1])
                    i += pattern.length
                    matched = true
                    break
                }
            }
            if (!matched) {
                out.push(source.charAt(i))
                i += 1
            }
        }
        return out.join("")
    }

    function applyTextOperation(text, op) {
        var source = String(text === null || text === undefined ? "" : text)
        if (op === "full_to_half") {
            var half = source.replace(/[\uff01-\uff5e]/g, function(ch) {
                return String.fromCharCode(ch.charCodeAt(0) - 0xfee0)
            }).replace(/\u3000/g, " ")
            return { "ok": true, "text": half }
        }
        if (op === "half_to_full") {
            var full = source.replace(/[\x21-\x7e]/g, function(ch) {
                return String.fromCharCode(ch.charCodeAt(0) + 0xfee0)
            }).replace(/ /g, "\u3000")
            return { "ok": true, "text": full }
        }
        if (op === "upper") return { "ok": true, "text": source.toUpperCase() }
        if (op === "lower") return { "ok": true, "text": source.toLowerCase() }
        if (op === "remove_spaces")
            return { "ok": true, "text": source.replace(/[ \t\u00a0\u3000]+/g, "") }
        if (op === "remove_linebreaks")
            return { "ok": true, "text": source.replace(/[\r\n]+/g, "") }
        if (op === "collapse_spaces")
            return { "ok": true, "text": source.replace(/[ \t\u00a0\u3000]+/g, " ") }
        if (op === "trim") return { "ok": true, "text": source.trim() }
        if (op === "symbols") return { "ok": true, "text": convertSymbols(source) }
        return { "ok": false, "text": source }
    }

    // ── romaji → kana (legacy QuickSymbolPanel table, pure JS) ────────

    function builtRomajiTable() {
        var table = {}
        var vowels = "aiueo"
        var rows = [
            ["k", "\u304b\u304d\u304f\u3051\u3053"],
            ["g", "\u304c\u304e\u3050\u3052\u3054"],
            ["s", "\u3055\u3057\u3059\u305b\u305d"],
            ["z", "\u3056\u3058\u305a\u305c\u305e"],
            ["t", "\u305f\u3061\u3064\u3066\u3068"],
            ["d", "\u3060\u3062\u3065\u3067\u3069"],
            ["n", "\u306a\u306b\u306c\u306d\u306e"],
            ["h", "\u306f\u3072\u3075\u3078\u307b"],
            ["b", "\u3070\u3073\u3076\u3079\u307c"],
            ["p", "\u3071\u3074\u3077\u307a\u307d"],
            ["m", "\u307e\u307f\u3080\u3081\u3082"],
            ["r", "\u3089\u308a\u308b\u308c\u308d"]
        ]
        var small = { "a": "\u3083", "i": "\u3043", "u": "\u3085", "e": "\u3047", "o": "\u3087" }
        for (var r = 0; r < rows.length; ++r) {
            var c = rows[r][0]
            var row = rows[r][1]
            for (var i = 0; i < vowels.length; ++i) {
                table[c + vowels.charAt(i)] = row.charAt(i)
                table[c + "y" + vowels.charAt(i)] = row.charAt(1) + small[vowels.charAt(i)]
            }
        }
        var extra = {
            "a": "\u3042", "i": "\u3044", "u": "\u3046", "e": "\u3048", "o": "\u304a",
            "ya": "\u3084", "yu": "\u3086", "yo": "\u3088", "ye": "\u3044\u3047",
            "wa": "\u308f", "wo": "\u3092", "wi": "\u3046\u3043", "we": "\u3046\u3047",
            "nn": "\u3093", "n": "\u3093", "n'": "\u3093", "-": "\u30fc",
            "shi": "\u3057", "sha": "\u3057\u3083", "shu": "\u3057\u3085",
            "sho": "\u3057\u3087", "she": "\u3057\u3047",
            "chi": "\u3061", "cha": "\u3061\u3083", "chu": "\u3061\u3085",
            "cho": "\u3061\u3087", "che": "\u3061\u3047",
            "tsu": "\u3064", "tsa": "\u3064\u3041", "tsi": "\u3064\u3043",
            "tse": "\u3064\u3047", "tso": "\u3064\u3049",
            "fu": "\u3075", "fa": "\u3075\u3041", "fi": "\u3075\u3043",
            "fe": "\u3075\u3047", "fo": "\u3075\u3049", "fyu": "\u3075\u3085",
            "ji": "\u3058", "ja": "\u3058\u3083", "ju": "\u3058\u3085",
            "jo": "\u3058\u3087", "je": "\u3058\u3047",
            "di": "\u3062", "du": "\u3065", "dzu": "\u3065",
            "vu": "\u3094", "va": "\u3094\u3041", "vi": "\u3094\u3043",
            "ve": "\u3094\u3047", "vo": "\u3094\u3049"
        }
        for (var key in extra) table[key] = extra[key]
        var prefixes = ["x", "l"]
        var smallVowels = "\u3041\u3043\u3045\u3047\u3049"
        for (var p = 0; p < prefixes.length; ++p) {
            var prefix = prefixes[p]
            for (var v = 0; v < vowels.length; ++v) {
                table[prefix + vowels.charAt(v)] = smallVowels.charAt(v)
                table[prefix + "y" + vowels.charAt(v)] = small[vowels.charAt(v)]
            }
            table[prefix + "tu"] = "\u3063"
            table[prefix + "tsu"] = "\u3063"
            table[prefix + "wa"] = "\u308e"
        }
        return table
    }

    function romajiToKana(text, katakana) {
        var source = String(text === null || text === undefined ? "" : text).toLowerCase()
        var table = builtRomajiTable()
        var consonantSet = "kgztdnhbpmrscjfwvylxgzkp"
        var out = []
        var i = 0
        var n = source.length
        while (i < n) {
            var matched = false
            var lengths = [4, 3, 2, 1]
            for (var l = 0; l < lengths.length; ++l) {
                var length = lengths[l]
                if (i + length > n) continue
                var seg = source.slice(i, i + length)
                if (table[seg] !== undefined) {
                    out.push(table[seg])
                    i += length
                    matched = true
                    break
                }
            }
            if (matched) continue
            var ch = source.charAt(i)
            if (consonantSet.indexOf(ch) >= 0 && ch !== "n"
                    && i + 1 < n && source.charAt(i + 1) === ch) {
                out.push("\u3063")
                i += 1
                continue
            }
            out.push(ch)
            i += 1
        }
        var result = out.join("")
        if (!katakana) return result
        var kata = []
        for (var k = 0; k < result.length; ++k) {
            var code = result.charCodeAt(k)
            kata.push(code >= 0x3041 && code <= 0x3096
                      ? String.fromCharCode(code + 0x60)
                      : result.charAt(k))
        }
        return kata.join("")
    }
}
