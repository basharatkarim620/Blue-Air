# Point Bust Template

Live demo: https://kedhar-components.pages.dev/#point-bust-template

```bash
npm install
npm run dev      # http://localhost:5173
npm run build    # production build in dist/
```

The template is `src/components/ui/point-bust-template.tsx`; `src/App.tsx` renders it.
React + Vite + Tailwind CSS v4, plus three.

License: MIT. Author: Kedhareswer Naidu (https://kedhar.pages.dev).

---

A dark, one-page portfolio for Kedhareswer built around a sculpted bust made of tens of thousands of square points.

**Hero**
- A giant pixel headline, *HI, I'M KEDHAR*, spans the screen and parts around the bust: the first words sit to its left, the name to its right. It is set in a hand-drawn bitmap face, and its inner letters dither out where they meet the head.
- The bust turns to look at your pointer.
- Under the pointer the points part and ripple like water. Their colour drifts slowly between lime and lilac.

**Scrolling** drives one sticky stage:
1. The headline blurs out. The screen pulls back into a dark frame on a pale page, and seven glass cards fly in from the camera:
   - two project cards;
   - an *Add a brief* chip;
   - a shortcut bar;
   - a *Shipped this week* chart;
   - a composer that types a brief on its own;
   - a *Sent* toast.
2. The cards fly back past the camera and the frame opens up again. The camera dollies into an extreme close-up of the face on the left, and the **Process** section scrolls in beside it. Its *Components shipped* chart switches between Day, Week and Month.
3. The head bursts into dust and re-forms on the right, beside the **Build** section, which ends on two stat cards.

Scrolling back plays all of it in reverse.

**Arrival:** the points gather out of a scatter and the headline's cells switch on. Then the nav, the badges and the tagline arrive one beat apart.

**Nav:** a pill with a live local clock, the three section links (a lime dot marks the section on screen) and one *Start a project* button. The grid button folds into a cross and opens a menu with all three sections. It works from the keyboard (Escape closes it and returns focus), and on phones it is the way to the sections.

**Footer:** a closing call with the same button, section links, contact details and *Back to top*.

```tsx
import PointBustTemplate from "@/components/ui/point-bust-template"

export default function Page() {
  return <PointBustTemplate />
}
```

## Props

| Prop | Default | Notes |
|---|---|---|
| `height` | `"100svh"` | Height of the sticky stage. Use a definite length, never a percentage. The scroll track is 9 stages tall. |
| `headline` | `"HI, I'M KEDHAR"` | The pixel headline. It splits at the space nearest its middle: around the bust on wide screens, onto two lines on phones. Put a `\n` in it to choose the split yourself. Letters, digits and `, . ' ! ? - &` are drawn; anything else becomes a gap. |
| `name` | `"Kedhareswer"` | Used in the hero line and the footer. |
| `email` | `"hello@example.com"` | Every `mailto:` link: the nav CTA, *Say hi*, *Add a brief*, the key chips and the footer. Set your own address. |
| `timeZone` | `"Asia/Kolkata"` | The clock in the nav. |
| `points` | `26000` | Points in the bust on a 900 px tall stage. The count scales with the stage height, so the points keep the same spacing (about 2.5 px on the hero) at every size. |
| `projects` | Project 01, Project 02 | `[{ title, count, image }, { … }]` for the two photo cards. `image` is a file name under `assetBase`. |
| `assetBase` | component site | Where `head.webp`, `p1.webp` and `p2.webp` live. Point it at your own copy to self-host them. |
| `className`, `style` | | Passed to the root. |

## Notes

- **Dependencies:** `three` (the point cloud) and React. There are no fonts to load: the headline is a hand-drawn bitmap face built into the component.
- **The bust** comes from a single image, `head.webp`. Its red channel holds depth, green holds shading and alpha holds the mask. It is sampled on a regular grid, which is what gives the close-ups their square-point texture. Where the points get small (the framed head, or phones at 1x), each one is nudged by up to two-thirds of its spacing so the grid can't beat against the screen's pixels. The bust and the two project pictures were generated with ChatGPT.
- **Reduced motion:** with `prefers-reduced-motion: reduce` there is no ripple, no intro and no dust flight. Scrolling still moves between the scenes.
- **Dark mode:** the site is dark by design. A `.dark` ancestor only darkens the pale page behind the frame.
