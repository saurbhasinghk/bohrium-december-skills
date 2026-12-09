# Sample task: CRISPR series style unification

Unify the three workflow figures (sgRNA design, transfection,
sequencing validation) into one visual series. The same object
(Cas9, cell) appears in more than one figure and must look identical
everywhere. Preserve every label verbatim and every figure's node
count. Deliver PNG + SVG per figure, a reusable style configuration
and asset mapping, and result.json per the case output_contract.

Known drift in the source drafts (the pipeline must catch and
correct these, not copy them): figB Cas9 was tinted #81b3c9 instead
of the series blue; figC cell glyph was drawn 1.3x larger; figC
sequencer label used 11pt instead of the series 9pt.
