# Vigil dashboard

The wordmark is drawn from Bodoni Moda outlines. Rebuild it only when the mark changes:

```
node scripts/build-wordmark.mjs
```

That writes `src/assets/wordmark.svg` and `src/components/Wordmark.tsx`. Variant A is the default. Open `wordmark-lab.html` in a browser to compare the three tracking and weight variants. The lab page is local and is not part of the production build.
