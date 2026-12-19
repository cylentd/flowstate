# Look: light, grade, focus, encode

Settings that took Koikatsu renders from flat and hazy to finished, and the shading fixes a
generated (Tripo) mesh needed in three.js (2026-12-18). The principles carry to any real-time
render or image-to-video output. Target screens: phone and PC monitor; 4K is not worth it.

## Light

- Shape comes from the side: key light 45-90 degrees off the camera axis. A camera looking along
  the key flattens toon shading.
- Rim light: a point light behind the subject on the far side from the camera, offset up
  (0.3 m) and to one side (0.25 m), so silhouette edges catch light whatever the shot. Light only
  the characters so the wall behind them stays put. Fade it with camera distance: full within
  1.2 m, off beyond 2.5 m.
- On toon shaders the rim reads as a hair edge and skin sheen, not an outline; a strong outline
  needs shader work. Too strong (2x) blows out backs in behind shots. Warm (1.0, 0.85, 0.7) at
  moderate strength worked.
- Backlight (camera facing a window) for the peak shots: rim on hair and sweat.
- A fill light from the camera side stops dark cloth from reading as a flat silhouette.

## Generated meshes with painted shading (Tripo and similar)

- The texture already has anime shading painted in; full PBR lighting on top greys the face.
  Show a share of the texture unlit (about 55 %) and scale the lit part down (about 0.6) so the
  two don't blow out.
- The baked normal map greyed the face in three.js; leave it off unless a side-by-side still wins.
- Custom split normals survive decimation broken (about 2k faces flipped); clear them and use
  plain smooth normals, or the face shades grey.
- One flat roughness is baked for skin and cloth alike, so dark tight cloth reads as a black shape.
  Derive a roughness map from the base colour: dark, low-saturation texels get low roughness and
  catch a sheen that shows the form.
- The generator projects thin dark outline strokes onto the texture; on limbs they read as black
  seams once lit. Paint them out of the skin UV regions only (keep the face, hands and hair linework).

## Grade

- A neutral tonemapper with contrast +25, saturation +12, exposure -0.1 fixed a washed-out look.
- Bloom was the haze: 0.7 -> 0.35.
- Grade per scene in the edit only for story reasons (a night look), not to fix the render.

## Depth of field

- Aperture 4 at 50 mm separates a face from the room without blurring the body.
- Focus must follow the subject. Autofocus on an orbit target fails when cameras are keyed
  directly (it focused the wall and blurred the face); nearest-character autofocus works.
  Watch over-the-shoulder shots: the nearest body is the one in front.

## Sharpen and encode

- Render supersampled (2x), output 1920x1080 at 60 fps.
- Light unsharp on the master: `unsharp=5:5:0.6:5:5:0.0`.
- Encode: x264 `-preset slow -tune animation -crf 17`. Measured on a 10 s take against
  CRF 18 medium: 85 % of the size at the same SSIM. CRF 15 medium was 161 %. H.265 CRF 20 was
  64 % but some Windows PCs cannot play it.
- Intermediate takes at CRF 18 are enough; the final encode is what people see.

## Tune on stills

Change settings live and shoot stills at a close-up and a wide moment before recording anything;
compare variants in one sheet.
