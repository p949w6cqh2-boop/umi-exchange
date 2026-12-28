"""Every word an alert can send by email: a line for the subject, and one below it.

The notice on the board says who and what. The email only says that something happened and where to look, because a
company carries it, and afterwards it lies in a mailbox for years. So nobody passes words along to an email: they name
one of these. A notice nobody wrote a letter for says "news".
"""

# What these mean stands in the notice and nowhere else, so they open the page of notices. The others open the ask,
# the offer or the match itself.
OPENS_YOUR_NOTIFICATIONS = {"news", "match_ended", "match_ran_out"}

LETTERS = {
    "news": ("There's news for you on the board", "Open your notifications to see what happened."),
    # an ask or an offer
    "someone_offered": ("Someone offered to help with your ask", "Open it to see who and what, and say yes or no."),
    "your_offer_fits": ("A neighbor could use what you offered", "Open it to see their ask, and say yes or no."),
    "asked_about_your_offer": (
        "A neighbor asked about your offer",
        "Open their ask. If what you have could help, offer it there.",
    ),
    "ask_ran_out": ("Your ask has run out", "Do you still need a hand with it? You can post it again."),
    "offer_ran_out": ("Your offer has run out", "You can post it again if you can still help."),
    # a match
    "waiting_for_your_yes": (
        "A match is waiting for your yes",
        "Contact opens once you say yes too. Open it to say yes or no.",
    ),
    "both_said_yes": ("You both said yes", "Open your match to see what comes next."),
    "they_shared": ("A neighbor shared a way to reach them", "Open your match to see it."),
    "is_it_done": (
        "Is your match done?",
        "If it's done, say so on the match page. If not, there's no rush. And if it isn't going to happen, you can "
        "cancel it there.",
    ),
    "done": ("A match was marked done", "Thank you for helping each other."),
    "not_done": ("A match was marked not done", "The ask is back on the board."),
    "someone_else_helped": (
        "Your offer to help has closed",
        "Someone else helped with this one. Thank you for offering.",
    ),
    "cant_help_after_all": ("A neighbor can't help after all", "Open it to see what comes next for your ask."),
    "match_ended": ("A match has ended", "Open your notifications to see what that means for you."),
    "match_ran_out": ("A match has run out", "Open your notifications to see what that means for you."),
    # for a coordinator
    "connect_them": (
        "Two neighbors need you to connect them",
        "They both said yes, but contact details were not shared on one side. Open the match to pass a message along.",
    ),
    "post_needs_a_look": ("A post needs a look", "Something on the board uses a word on the review list."),
    "concern_raised": ("A neighbor raised a concern", "Something on the board was flagged for review."),
    "report_reviewed": (
        "Your report was reviewed",
        "A coordinator looked into the concern you raised. Thank you for speaking up.",
    ),
}
