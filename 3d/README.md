# 3D model dresa

`public/dres-3d/dres-L.glb` je napravljen u Blenderu iz pravog kroja (`Kroj-Odrasli-L.pdf`):
delovi kroja se sašiju simulacijom tkanine oko lutke, a UV mapa je raspoređena tačno kao kroj
(u centimetrima), pa sajt crta dizajn po delovima kroja.

## Ponovno pravljenje (npr. za drugu veličinu)

Treba Blender (testirano na 5.1). Iz korena projekta:

```bash
BLENDER="/c/Program Files/Blender Foundation/Blender 5.1/blender.exe"
PY="/c/Program Files/Blender Foundation/Blender 5.1/5.1/python/bin/python.exe"

# 1. konture iz PDF kroja → JSON u cm (redosled: leđa, prednji deo, rukav)
"$PY" -I 3d/pdf2json.py "putanja/Kroj-Odrasli-L.pdf" build-3d/pieces.json

# 2. lutka: čovek iz MPFB-a (MakeHuman za Blender, mora biti instaliran i uključen)
#    vrednosti su MakeHuman klizači 0..1; skripta ispisuje visinu i obim grudi
"$BLENDER" -b -P 3d/make_mannequin.py -- build-3d/covek.blend height=0.55 muscle=0.55

# 3. šivenje + simulacija + izvoz (oko 1 minut); bez BODY koristi prostu lutku od cilindara
BODY="$PWD/build-3d/covek.blend" "$BLENDER" -b --factory-startup -P 3d/build_jersey.py -- build-3d/pieces.json build-3d/out

# 4. model u sajt
cp build-3d/out/jersey.glb public/dres-3d/dres-L.glb
```

U `build-3d/out` se dobijaju i `layout.json` (raspored delova u UV mapi), `jersey.blend`
(za otvaranje u Blenderu) i kontrolne slike `preview_*.png`.

Porub: donji porub je `HEM_BODY` cm (podrazumevano 2,5) i oduzima se od dna prednjeg dela i leđa.
Za porub rukava se koristi dodatak ispod linije savijanja iz kroja. Oba se posle simulacije
presavijaju ka unutra. Tekstura sa dvoiglenim šavom postoji samo u `jersey.blend`, ne izvozi se
u GLB. Primer: `HEM_BODY=3 BODY=... "$BLENDER" -b --factory-startup -P 3d/build_jersey.py -- ...`

Okovratnik: traka od istog materijala, presavijena napola, gotova visina `COLLAR_H` cm
(podrazumevano 2). Seče se na 88% obima izreza, pa se pri šivenju rasteže i naleže na vrat.
U UV mapi je traka cela, kako se seče: spoljni sloj, linija savijanja na visini `COLLAR_H`, pa
unutrašnji sloj. Iznutra, preko šava na leđima, ide traka za vrat (1 cm) od ramena do ramena.

Fizika: posle spuštanja dresa skripta ga još tri puta simulira dok se okreće oko lutke (miran,
levo, desno, `SWING_W` rad/s). Razlika se izvozi kao dva morph target-a (`SwingL`, `SwingR`).
Sajt ih meša preko opruge po brzini okretanja, pa se dno i rukavi zanesu i smire. `SWING=0`
isključuje ovaj korak.
Delovi dodati posle simulacije (porub, okovratnik, traka) vezani su za lokalni pravac tkanine, pa
se pri zanošenju okreću s njom. Unutrašnji sloj poruba (`INNER_ROWS` redova) postavlja se tačno
ispod spoljne tkanine, i u mirovanju i u svakom morph target-u, a pomeranje tkanine uz otvore
(`OPEN_RINGS` redova) se ispegla, pa porub ne probija kroz površinu ni pri okretanju.

Šavovi: simulacija šivenja ostavlja šavove cik-cak, pa se svaka linija šava ispegla po dužini
(`SEAM_SMOOTH` prolaza, podrazumevano 12), a tkanina pored nje je prati.

## Gotovi dizajni iz pripreme za štampu

Treba Python sa PyMuPDF, numpy, Pillow i scipy. Skripta u PDF-u za štampu nađe delove dresa
veličine L (po obliku kroja, i kad su okrenuti) i traku za kragnu, pa napravi:
- `build-3d/dizajni/ID.pdf`: jedan dres, delovi uspravno;
- teksturu, masku boja i sličicu u `public/dres-3d/dizajni/`.

```bash
# 1. pregled: nađe sve kompletne dresove L u PDF-ovima i nacrta ih numerisane
python 3d/design_from_print.py scan "putanja/*.pdf"
#    → build-3d/dizajni/pregled.png (+ pregled.json)

# 2. dodaj izabrani broj sa pregleda (oko 30 s, poziva Blender za 3D sličicu)
python 3d/design_from_print.py add 3 fk-primer --label "FK Primer"

# uklanjanje sa liste
python 3d/design_from_print.py remove fk-primer
```

`add` napravi teksturu (4k i 2k), masku boja i 3D sličicu (`3d/render_design.py`, dres iz
`build-3d/out/jersey.blend`) u `public/dres-3d/dizajni/`, i sam upiše dizajn u
`src/lib/jersey-designs.json`, odakle ga sajt čita. Isti ID ponovo pregazi stari unos.
Maska označava osnovnu boju (najveća površina: nijansa, crna, bela ili siva) i drugu boju, da bi
kupac mogao da ih menja na sajtu. Rukavi bez štampe dobiju boju prednjeg dela. Dizajni su
kupčevi: pre objavljivanja na sajtu pitati kupca.

Ako se promeni kroj, prepiši nove vrednosti iz `layout.json` u `src/lib/jersey-3d-layout.ts`
(pozicije i veličine delova, visine pazuha, ramena i vrata).

PDF mora imati delove kao zatvorene konture, redom: leđa, prednji deo, rukav (sa porubom
ispod linije savijanja). Ostali delovi (npr. šorc) se preskaču.

Napomena za instalaciju MPFB-a: Blenderov ugrađeni Python ima zastarelu listu sertifikata, pa
preuzimanje dodataka iz Blendera puca sa „certificate has expired". Zaobilaznica: preuzeti zip
sa extensions.blender.org preko browsera ili curl-a, pa
`blender -c extension install-file -r user_default --enable add-on-mpfb-v2.0.18.zip`.
