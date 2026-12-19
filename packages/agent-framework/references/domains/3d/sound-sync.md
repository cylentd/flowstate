# Sound and sync

## Mouth timed to voice (loudness lip sync)

When the voice is added in the edit, not in the render, time the mouth at build time:
1. Map each voice clip from the final timeline back onto the takes it plays over (the edit plan's
   segments: final time -> take and time inside it).
2. Read the clip's loudness every 50 ms (RMS), normalised to the clip's 95th percentile.
3. Follow it with a fast attack (40 ms) and slower release (140 ms), like a jaw in speech.
4. Map to a mouth-open range of 0.3-1.0: silence keeps the lips parted for breathing.
5. Key it every 0.1 s with eased curves.

Consequence: the voice picks must exist before the scenes are built. Draft the edit plan (segments
and voice) first; bubbles can wait for the takes. Skip shots where an animation already drives the
mouth or the scene keys the mouth by hand.

This is amplitude sync, enough for breathing, effort sounds and short calls. Speech with visible
vowels would need phoneme (viseme) detection.

## Where sound lives

- Renders record no audio; the edit adds voice loops, impact SFX and muffling.
- One breathing loop per scene, crossfaded at the cut (0.3 s in, 0.4 s out); the peak line
  lands on the face close-up.
- Off-screen sound heard through a wall: low-pass at 650 Hz twice and raise the gain.
