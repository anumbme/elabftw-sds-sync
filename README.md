# elabftw-sds-sync

Finds the right safety document for each chemical in an [eLabFTW](https://www.elabftw.net) notebook and attaches it.

File names are not reliable: a PDF called `Toluene` can describe xylene, `Glycerin` and `GLYCEROL` are the same
substance, and ethanol is one letter away from methanol. A wrong safety document is worse than a missing one, so this
tool attaches a file automatically only when two independent signals agree. Everything else goes to a person.

## Try it

Needs Python 3.12 or newer. The demo uses made-up files and a pretend eLabFTW server on your own computer.

```
python -m pip install .
python -m elabsds demo
python -m elabsds review --report demo/report.csv
```

## How it works

1. **Read**: take the CAS number and product name from each PDF. CAS numbers have a check digit, so typos are detected.
2. **Match**: compare the name, its German and English synonyms, and the CAS number with the notebook.
3. **Decide**:

   | Signals | Decision |
   | --- | --- |
   | Name and CAS number agree | approve |
   | Name agrees with both the file name and the PDF content | approve |
   | CAS number agrees and the names are similar | approve |
   | CAS conflict, other concentration or isomer, mixture, ambiguous synonym | review |
   | Only the file name fits, or the name is merely similar | review |

4. **Review**: a local page shows the PDF beside the suggested resource, with Approve and Reject.
5. **Upload**: a dry run by default. Files already attached are recognised by their SHA-256 hash, and each upload is
   checked on the server.

## Use it with your notebook

Copy `config.example.ini` to `config.ini`, fill in the URL and folder, and set the key in `ELAB_API_KEY`.

```
python -m elabsds synonyms          # optional: more names from PubChem, sends CAS numbers only
python -m elabsds match             # writes report.csv
python -m elabsds review            # decide the doubtful ones
python -m elabsds upload            # dry run
python -m elabsds upload --limit 3 --apply
python -m elabsds upload --apply
```

## Measure the accuracy

```
python -m elabsds label --n 200     # random sample; fill in item_ids by hand ("none" if nothing fits)
python -m elabsds benchmark
```

This prints precision and recall, with a 95% confidence interval for precision, for four methods: fuzzy names only,
the rules without synonyms, the rules with synonyms, and the rules plus review suggestions. The demo prints the same
table for 25 made-up files. Those files were written to exercise the rules, so that table is **not** evidence of
real-world accuracy.

## Tests

```
python -m unittest discover -s tests
```

They cover the matching rules, uploads that fail halfway, repeated uploads, changed files and the review page.

## Limits

- Scanned and encrypted PDFs have no readable text here, so they always go to review.
- The tool does not check whether an SDS is current or comes from the right supplier.
- "Approve" means the substance matches. It does not replace a safety assessment.

Built with Python and developed with AI assistance.
