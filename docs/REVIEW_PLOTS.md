# Engineering review figures

Install `alignment-checker[review]` to generate the Matplotlib figures. The
figures take the same read-only review as the HTML document. Matplotlib loads
only when a figure is requested. The HTML needs a browser with JavaScript and
works offline.

```python
from pathlib import Path

from alignment_checker.review_demo import demo
from alignment_checker.review_html import review_html
from alignment_checker.review_plots import overview_figure, profile_figure, section_figure

review = demo(gap=True)
overview_figure(demo(whole=True)).savefig("overview.pdf")
profile_figure(review).savefig("profile.pdf")
section_figure(review, 25500).savefig("section.pdf")

with Path("review.html").open("x", encoding="utf-8") as report:
    report.write(review_html(review))
```

The plan overview shows the sampled window and context in the declared CRS at
equal plan scale. Pass `demo(whole=True)` for 60 km coverage while using the
focused review for section inspection. The overview marks critical baseline
samples and lists their chainages and signed depth changes in decreasing
order of change magnitude. The profile uses baseline ground
chainage, distinguishes design and terrain, and shows design, ground and depth
changes. With fixed alignment geometry, changes to the depth come from
changes in the terrain, as in `demo(fixed=True)`.

The section function accepts an exact sampled baseline chainage. Each panel
shows its own native station, native centreline and offsets in metres, positive
to the left of the local alignment direction. The centreline level marker
represents the declared design reference level. Gaps indicate missing terrain.
Connecting lines are guides between supplied samples. Use the supplied sampled
levels and provenance for engineering screening.

In HTML, select a chainage, click a plan or profile trace, or choose a critical
location to update the views and the evidence table. Window and editable
boundaries are locked. The evidence table gives native chainage and coordinates,
design and terrain elevations, signed depth, revision-qualified sources,
terrain resolution and coverage. Baseline and option sections share display
ranges to aid comparison of their independently sampled offsets. The HTML
contains all plotted review data. Handle the file according to the underlying
data permissions.
