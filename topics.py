"""Work out what an assignment is about when its title does not say."""
import re

from rank import STOP

# Words that describe the paperwork, not the subject.
ADMIN = set("""answer answers assigned assignment assignments attach attached attempt attempts available book browser
canvas chapter class click complete completed course credit deadline directions document docx due each enter essay
every exam exercise exercises extra file files final find finish following format friday grade graded grading group
hand handwritten here homework hour hours hw include instructions instructor lab late lecture link lockdown make
midnight midterm minutes module monday name neatly note notes number online open page pages paper pdf photo pm point
points post practice prepare problem problems professor project question questions quiz read reading remember required
review rubric saturday scan section see set sheet show single start student students submission submit submitted
sunday syllabus take template textbook thursday time today tomorrow tuesday turn turned type unit upload video view
watch wednesday week work worksheet write written zip""".split())


def topic_words(text, limit=6):
    """First few words that could name a subject, or "" if there are none."""
    out = []
    for word in re.findall(r"[A-Za-z][A-Za-z'+#-]*", text):
        low = word.lower()
        if (len(low) > 2 or len(low) == 2 and word.isupper()) and low not in STOP and low not in ADMIN and low not in map(str.lower, out):
            out.append(word)
        if len(out) == limit:
            break
    return " ".join(out)
