# Hero photographs

Every page header now uses a photograph.

| Page | File | Source | Credit |
|---|---|---|---|
| Home | `home.jpg` | https://www.pexels.com/photo/women-harvesting-in-verdant-vegetable-field-41369950/ | Aravind P.S / Pexels |
| Methodology | `methodology.jpg` | https://www.pexels.com/photo/person-harvesting-rice-in-a-farm-8194970/ | Thành Peter / Pexels |
| Contributors | `contributors.jpg` | https://www.pexels.com/photo/tropical-banana-harvest-in-lush-plantation-40938514/ | Samuel Meira / Pexels |
| Get involved | `involved.jpg` | https://www.pexels.com/photo/two-people-on-rice-field-14348416/ (West Nusa Tenggara, Indonesia) | Fahry Samalewa / Pexels |
| Contact | `contact.jpg` | https://www.pexels.com/photo/3266777/ (West Java, Indonesia) | Tom Fisk / Pexels |

## All five are from Pexels (since 4 December 2026)

The Pexels licence allows free use, including modified, without asking; credit is not required but is
given on each photograph. It does not allow selling unaltered copies or implying that the people shown
endorse anything. Names and licence were read from each photo page on 4 Dec 2026.

The photographs used before were replaced because their rights could not be shown: the Methodology image
was an Adobe Stock file (162870948, © Oulailux), the Get involved image came from the International Budget
Partnership's website (Bolgatanga, March 2022), the Contributors image could not be traced, and the Home
image was an FAO photograph (Olivier Asselin). Do not put them back without a licence.

## Swapping a photograph

Put the file here and name it on that page's header in `index.html`:

```html
<figure class="hero-art" data-photo="img/involved.jpg">
```

Remove `data-photo` to go back to the artwork. Each page is independent.

- About 1600 by 1100 pixels is plenty. The box is roughly half the page width
  and 320 to 400 pixels tall, and the image is cropped to fill it.
- Keep each file under about 400 KB, or the page gets slow on a phone.

## Partner logos are still text

The partner band at the foot of the About page sets each partner's name in type,
because no logo files were supplied. To use a real logo, put the file in
`img/logos/` and swap the `<span>` for an `<img>`:

```html
<a class="logo" href="https://www.cirad.fr" target="_blank" rel="noopener">
  <img src="img/logos/cirad.svg" alt="CIRAD">
</a>
```

SVG is best, or PNG at about 200 pixels tall on a transparent background. Logos
are drawn at 38 pixels tall. Most partner logos are dark on transparent and will
disappear in dark mode, so either use a version that works on both, or ask for
one and add a rule in `styles.css`.

The partner links were written from the organisations' usual addresses. Check
each one before the site is promoted.

## Credits on the page (December 2026)

Each credit now sits on its photograph, not in the footer. Home: Olivier Asselin / FAO.
Methodology, Contributors (about.webp), Get involved and Contact still read "Photo credit to follow";
replace that text in index.html when the credit is known.

## Logos (December 2026)

`logos/alliance.png` and `logos/cirad.png` were trimmed and resized from the files Lolita downloaded on
4 Dec 2026. The CGIAR Multifunctional Landscapes Science Program is still shown as text: no logo file yet.

## Logos

`logos/alliance.png` and `logos/cirad.png` had a white background, removed on
7 Dec 2026 (white and the soft edge made see-through, colours left solid).
`logos/alliance-dark.png` is the same Alliance logo with its black lettering
turned white; the dark theme swaps it in through `styles.css`.
