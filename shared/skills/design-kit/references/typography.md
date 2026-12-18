# Typography

Ten small techniques. Sizes, families and weights come from frontend-design or unslop's tokens; these fix what happens inside a line.

1. **Reserved bold width.** A label that turns bold on hover or selection widens and shoves its neighbours. Reserve the bold width with a hidden copy.
   ```css
   .tab::after { content: attr(data-label); font-weight: 600; visibility: hidden; height: 0; overflow: hidden; display: block; }
   ```
2. **Text-box trim.** Trim the empty space above cap height and below the baseline so text centres in buttons and badges by eye. Check support; without it, text sits a pixel or two low.
   ```css
   .btn { text-box: trim-both cap alphabetic; }
   ```
3. **Underline offset.** Default underlines cut through descenders. Move them down and thin them.
   ```css
   a { text-underline-offset: .2em; text-decoration-thickness: 1px; }
   ```
4. **Superscript spacing.** `<sup>` pushes its line apart. Stop it.
   ```css
   sup { line-height: 0; }
   ```
   Or use the font's real superscripts: `font-variant-position: super`.
5. **Fluid type.** Headline size scales with the viewport between two limits, no breakpoints.
   ```css
   h1 { font-size: clamp(2rem, 1.2rem + 3vw, 3.5rem); }
   ```
6. **Small caps for acronyms.** Strings of capitals (NASA, PDF, CSR) shout inside body text. Set them a step smaller.
   ```css
   .acr { font-variant-caps: all-small-caps; letter-spacing: .02em; }
   ```
   Only with a font that has real small caps; faked ones look thin.
7. **Curly quotes.** Use ’ “ ” in copy, never ' and ". Straight quotes belong in code.
8. **Middle truncation.** For file names and IDs the end matters: `quarterly-rep…final-v3.pdf`, not `quarterly-report-2026-…`. CSS can only cut the end, so do it in JS: keep the first and last N characters.
9. **Auto hyphenation.** Narrow columns of justified or long-word text get ragged gaps. Needs a `lang` attribute on the page.
   ```css
   p { hyphens: auto; }
   ```
   Pair with `text-wrap: pretty` (check support) to avoid a lone last word.
10. **Line-clamped titles.** Cap long card titles at two lines with an ellipsis instead of letting cards grow uneven.
    ```css
    .title { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; overflow: hidden; }
    ```

Related, set in the finish list: `tabular-nums` on changing numbers, `text-wrap: balance` on headlines.
