# What's new on UMI Exchange

> Plain-language patch notes for the people who use the board — kept current on every merge.
> (Developers: the full story lives in git history; the brain's `context.md` carries the handoff.)

## Unreleased

- **When your ask runs out, you get a question, and a way back.** An ask stays up for 30 days, unless your
  community picked another number. If nobody was on it by then, all you read was "expired," and asking again
  meant typing it all over. Now we ask if you still need a hand with it, and "Post it again" opens the form
  with your words in it. How to reach you isn't copied, so you choose that again.
- **Coordinators still see an ask after it runs out.** It used to leave their page the same day, as if somebody
  had helped. Now it stays on a list of its own for 30 days, or until it's posted again. And a red number of
  days means two weeks or more. It used to be red for everybody.
- **Two parts the site is built from are newer.** One of them is the filter that keeps the pages coordinators
  write to plain words, lists and links.
- **Our emails keep your words to themselves.** An email from the board used to say what you asked for and
  who answered. Now it says that something happened, like "Someone offered to help with your ask," and the
  rest is waiting for you on the board. Coordinators' reminders work the same way: how many are late, and
  nothing about whose.
- **A password link works for one day.** It used to work for three. If yours is too old, the page it opens lets
  you ask for a new one.
- **Sign up with your own name.** "Maria Garcia" and "O'Shea" used to be turned away, because a username
  can't hold a space or an apostrophe, and the page never said so. Now type your name the way you write
  it. The next page tells you what your username is, and typing your name the way you did the first time
  still signs you in.
- **Neighbors see a name, never your email or your phone number.** If your username was one of those and
  you left the name box empty, everyone on the board saw it. Now we ask what neighbors should call you,
  and the page shows you what they'll see before you join. If you start a community, you pick your name
  there too.
- **You can see where to type.** On the case notes pages the boxes had no edge, white on white, and on a
  phone some of them ran off the side of the screen. Now they look like every other box on the site, and
  they fit.
- **When the site says no, it says why.** On the case notes pages a mistake used to end in "Try again in a
  moment," or in nothing at all. Now the words stand right under the box: "Check the year." Or they come
  up on the screen: "They can't open this case yet. Give them access first."
- **Case notes can be read out loud.** Forty-three boxes on those pages had no name a screen reader could
  say. Now every one of them does. And a link in the middle of a sentence is underlined, so you don't
  have to tell it by its color.
- **A visit you wrote down with no signal doesn't wait behind another one.** If one note on your phone
  couldn't be saved, the notes behind it stayed on the phone too. Now each note goes in by itself.
- **If a visit note can't go in, your phone tells you why.** A note you wrote with no signal used to say
  "syncing" for good when its case had been closed since, or its date was off. Now the page says which
  note it is and why. You can open it again and put it right, or take it off your phone. Who came along
  is saved with it too.
- **With no signal, the visit page is the one you last opened.** Your phone kept it from the very first
  time, so newer cases were missing and the date was old. Now it keeps the page as you last saw it, says
  when that was, and forgets it when you sign out.
- **One bar of signal doesn't cost you your note.** Sometimes a phone says it has a signal and nothing gets
  through. A visit note you saved then could be gone. Now your phone holds on to a locked copy until the
  site says it has the note. If there's no answer in a few seconds, you can go on with the next one, and
  your phone sends the first as soon as it can.
- **Two people with one name.** A first name is enough here, so there can be two Marias. When a coordinator
  picks somebody from a list, to help with a case, say, each Maria now also comes with the day she joined, so
  it's the right one. You find your own day in your account settings.
- **You pick the kind of help yourself.** When you asked for help, the first tile was already picked. If you
  missed it, your ask went out as the wrong kind, to the wrong neighbors. Now nothing is picked until you
  tap it, and if you forget, the page asks. Reports start on "Pick one" too.
- **If someone is in danger, call 911 first.** The page where you ask for help now says so, right under "How
  urgent?". Neighbors may not see an ask for a while.
- **A case note is never lost to the password.** Case notes ask for your password again every few hours. That
  could happen while you were writing, and take your words with it. Now the page asks when you open it, so
  you have an hour or more to write. And if it does run out, your words stay where they are, and the page
  tells you what to do.
- **Save says it saved.** You press Save on a case note, the page says "Saved to the case," and the form is
  empty again. Pressing twice still makes one note.
- **Nothing stays behind in the browser.** To make Back quick, the browser kept a copy of the pages you had
  open, even after you signed out. The next person at a shared computer could have read it. Now it keeps
  none.
- **Search finds a kind of help by its name.** Type "Rides" and you see the rides, also when nobody used that
  word.
- **Opening a case for somebody who's been here before.** The list of people says who each of them is, the way the
  case list does, and which case is theirs. The list of consents goes by the name on the board and the day they
  agreed, and only what they agreed to with your community is in it.
- **It looks before it erases.** The board erases old details by itself: a name in an ask a year after it's over, and
  what a case says seven years after it closes. If its clock is ever wrong, that could go too early, and it never
  comes back. So when something looks overdue it erases nothing, and asks whoever runs the server first.
- **Small print you can read.** A few words were too pale for tired eyes, "Leave this community" among them. Now
  they're as dark as the rest.
- **A forgotten username only ever goes to the email on your account.** The same goes for a new password.
- **A tireless neighbor walks through the whole site.** Before anything new goes live, a test opens every
  page there is, reads the name of every box and types something odd in it. It found five small corners
  that ended in "Something went wrong," and those are fixed.
- **What the site is built from stays put.** Every new version used to pick up the newest of everything
  that same minute, so what went live was never quite what we had tested. Now there's a list with the
  exact version of every part, a file that isn't the one on the list is turned away, and what goes live is
  what we tested. Once a month we look at what's newer; the first look, in December, moved on the tools that
  test the site. And 35 tools the site never needed stay out of it.
  The tools that make the look of the site are on a list like that too now, moved on to versions without known holes.
- **If the server ever has to be built again, the saved copy goes all the way back in.** Everything in
  it went back, and then it stopped at the very last step. We found that by trying one out, and fixed it.
  Then we rebuilt the whole site from a saved copy on a practice machine, with made-up people, and it
  answered.
- **The copy we save each night is locked.** Every night the site saves a copy of itself, in case the
  server ever breaks. Now each copy is locked before it's saved anywhere, and the key that opens it isn't
  on the server. Someone who got hold of one couldn't read it.
- **When a match is over, your number isn't left lying around.** Two weeks after a match is marked done,
  its page stops showing how to reach each other, to you, to your neighbor and to coordinators. Until
  then it says which day that is. If you change your number after it's done, the new one isn't shown
  there at all. What a neighbor already wrote down stays with them.
- **"Is this one done?"** A month after you and a neighbor both say yes, the match page and your home page
  ask. Say it's done, or tap "Not yet" and we'll ask again in a month. If you don't answer, nothing
  changes.
- **With very large text, the top of the page holds together.** The name at the top used to break into
  single letters and cover what was under it. Now its words stay whole, the bar moves out of the way when
  the screen is small, and "Sign out" is big enough for a finger. Coordinators can also open Settings from
  the home page.
- **"Still there?" only asks.** When you've been quiet for a while, a box asks if you're still there.
  Tapping it answers it and nothing else, and you're back where you were.
- **The privacy page says how long we keep each thing.** It said everything you share has an expiry date.
  Some of it does. Your name, your email, your number and the words in your posts stay until you change
  them or ask us to erase you, and now the page says so.
- **With large text on your phone, you can reach every button.** Before you say yes to a match, block
  someone, or sign out, a box asks if you're sure. With your phone's text turned up, that box grew taller
  than the screen and didn't scroll, so "Yes, Accept" could be out of reach. Now it scrolls, and it opens
  at its first words. The one that asks before you sign out shows its title again. A screen reader reads
  out the question, and the Escape key puts the box away.
- **If an update breaks something, the site is back sooner.** Putting the last version back used to need
  one particular computer. Now whoever looks after the site can do it from any screen, in about two
  minutes, and nothing you saved is lost. And an update that has started finishes, even if the connection
  to the server drops halfway.
- **If an email doesn't go out, the page says so.** When you signed up, it said "We've sent a confirmation
  link" even when our email had failed, and you waited for a letter nobody had sent. Now it tells you, and
  what you can do instead: try again later, or ask a coordinator to vouch for you in person. "Send the
  link again" says so too, where it used to end on an error page. And when someone signs you up in person
  and the email fails, they hand you a paper code, so you still have a way back in. Whoever runs the site
  can have their phone told when its email stops working.
- **Matched, but you only have each other's name? Now you can share a number right there.** An ask or an
  offer says how to reach you before you know who will answer. So two neighbors who both picked "Through
  a coordinator" could say yes and have no way to call. Now the match page lets you share your phone
  number or your email with that one neighbor, for that match. You see what you're sharing before it
  goes. Coordinators see that you shared something, never what. You can stop whenever you like, though
  your neighbor may have written it down.
- **The join page says whose account is open.** On a phone or tablet a neighbor was just using, someone new
  could type their own name, press Join, and carry on in that neighbor's account without knowing it. Now
  the page names the account, with "Not you? Sign out" beside it, and signing out there brings you back to
  your invite code.
- **Sign-up names every step.** With an invite code you make an account, tap the link in the email we send
  you, and then join. The pages used to skip the one in the middle. The email box says what to do if you
  don't have one: leave it empty, and a coordinator can vouch for you in person. If you have to wait for
  that, the page shows the code you came with, so you can keep it.
- **On a phone, words stay whole and your alerts fit the screen.** The bar at the top used to break words
  in the middle, like "Communit" and "y Settings", and beside a long community name they fell apart into
  single letters. Tapping the bell opened a list whose left side was off the screen. Now the list is as
  wide as your phone, the bar says less and says it whole, and coordinators can read the list of waiting
  asks without words being squeezed.
- **When you're matched, the page says whose turn it is to reach out.** If you share no phone or email,
  it used to say contact details were shared between the two of you. So you waited for a call the other
  person had no way to make. Now it says they see only your name, and that you can reach out first. When
  neither of you shares anything, it says that too. And if you're the only coordinator in a community,
  "Through a coordinator" isn't offered to you any more, because that would be you. You pick a way that
  reaches you, and nothing is picked for you.
- **If your helper can't come after all, you hear it plainly.** The notice used to say only that the
  match was cancelled. Now it says your neighbor can't help with this one, and that your ask is back on
  the board. The match page says so too, and opens your ask. Before anyone cancels, it reminds them that
  you may not see the notice right away, and to tell you themselves first if they can.
- **Come back, and you find your own board.** The front page used to tell people who already belonged to
  a community to join one, with an invite code, as if they had never been here. Now its main button
  names your community and takes you there. The name at the top of a page leads home too, and so does
  "Go home" when a page is missing. If you were signed out for sitting still, signing back in from the
  front page takes you home as well.
- **An ask isn't called answered until somebody is really on it.** An offer that could no longer happen
  still counted: one that was taken down, or from a neighbor already helping someone else. The ask went
  quiet on the home page and on the coordinators' list, and whoever asked was forgotten. Now it stays in
  front of people until two neighbors have said yes, or an offer that can still go ahead is waiting.
- **If someone is waiting for your answer, your home page says so first.** It used to say nothing was
  waiting while a neighbor's offer sat in your alerts. Now the first card says who offered to help, and
  opens the match so you can say yes or no. And a board where nobody has asked for anything yet says
  that, where it used to say every ask had an answer.
- **Blocking someone also says no to an offer still waiting between you.** The words beside the button
  say so before you press it. They read what anyone reads after a no, and they aren't told about the
  block. If you had both already said yes, ending it is still up to the two of you.
- **"Join with your code" starts you in the right place.** On a community's own public page, that
  button used to open the sign-in page, even if you had no account yet. Now it makes your account
  first, then asks for your code. Been here before? Signing in is right under it, and it brings you
  back to the page you were on.
- **Scan an invite code and you know what to do next.** Opening a community's join link without an
  account used to land you on "Welcome back", with "Create an account" in one small line at the bottom.
  Now the page says you have an invite code, and the first button makes your account. Been here before?
  Signing in is right under it. If you go straight on in that same browser, your code is already filled in
  when you get to the join page.
- **You hear about the invite code before you sign up, not after.** Joining a community takes a code
  from someone in it. The front page and the sign-up page say so now. Starting your own community
  doesn't take one.
- **Our emails use the name you know.** They said "UMI Exchange" or "[UMI]", which you had never seen
  on a page here. Every one now says Reciprocal Aid Network, and a notice's subject is simply what
  happened.
- **A coordinator can end a match you haven't both said yes to, and you are both told.** Some matches
  shouldn't go ahead: two people paired by mistake, or a post that has to come down. Until now only the
  two of you could turn one down, so a coordinator could be stuck. Now a coordinator has a button for it
  while either of you is still deciding. You each get a notice that says a coordinator ended it, and you
  can ask them why. Your ask stays where it is. Once you have both said yes, ending it is yours alone,
  even if a coordinator still has the old page open. The coordinators' own record shows who ended a
  match, never whose.
- **When something ends, you get a real page and a way on.** Taking your ask down while a neighbor's
  offer waited used to answer with one bare line. Now the page says who is waiting and opens the match
  for you. A notice about a match opens that match. When an old notice or email leads to something that
  is gone, the page says so and points you to the board. If an offer or an ask runs out, or someone
  cancels before you both said yes, the other person hears about it, and hears what they can do next.
  And where nobody but the two of you coordinates, the site no longer says a coordinator will pass
  your message along.
- **The server's logs leave you out.** They say which page was opened, when, and what went wrong. They
  also used to keep each visitor's internet address, and now and then an email address beside an error.
  From here on they leave out both, along with what you searched for and the private part of any link
  we send you. They stop at a set size too, and the privacy page says all of this in its table. On
  reciprocalaid.network, the web server's old log, with those internet addresses in it, was deleted on
  December 24, 2026.
- **A report about a coordinator goes to the other coordinators, never to that one.** They aren't told
  about it, it isn't on their reports page, and they can't close it. Before you write a word, the form
  says who will read it. When nobody else would, there is no form: it says so, and names who to go to
  instead. An admin can name that person in Settings, under "A problem with a coordinator". Ask them
  first.
- **A post that was reported can still be looked into after it is taken down.** It leaves the board
  right away, as before. What it said stays beside the report until a coordinator closes that report,
  and then it is deleted. From there a coordinator can also remove whoever posted it. The privacy page
  has this in its table.
- **If you blocked someone, the site tells you so, and only you.** Try to set up a match with a neighbor
  you blocked and it says the block is why. The other person isn't told, as the words beside the button
  promise.
- **One tap or two, your ask goes up once.** A quick second tap on "Post This Need", a second try after
  your signal dropped, or a phone quietly sending it again by itself could put the same ask on the board
  twice. Now the second one finds the first, and offers work the same way. One that differs in anything
  is still its own, and so is the same one ten minutes later.
- **Small things put right before the first sign-ups.** Opening the link in your confirmation email a
  second time says your email is confirmed, where it used to say the link was no good. A post somebody
  took down opens only for the neighbor it connected them with, and for coordinators. When you block
  someone you were matched with, that match's page tells you, and only you, what the block did. "Reach
  out kindly" shows only when there is a phone or an email to do it with. The page for writing up a
  visit names people only when there is a case to write about, and the quick check while you type on a
  case's page answers about typed words and nothing else. And the record of a vouch no longer keeps
  anyone's name.
- **Posting an ask lands you on a real page.** With a confirmed email, you could end up on a page of
  loose cards with no menu, and nothing to say it had worked. Now the board opens in full with "Your
  need has been posted!" at the top. What you typed still stays on the screen if your signal drops.
- **A post you take down is gone for everyone else, and a block covers old matches too.** When an ask
  that connected two neighbors is deleted, we keep it so that either of them can still report a
  problem. Now it is off the home page as well, and it opens only for the two of them and for
  coordinators. The same goes for an offer you take back. And once there is a block between two
  neighbors, the page of a match they once had shows each of them the other's name, and no phone or
  email. The words beside the block button say so.
- **Nobody is left waiting for news we can't send.** When someone offers to help a neighbor and no
  email from us reaches that neighbor, coordinators now see them at the top of the dashboard, longest
  wait first. A coordinator can tell them in private and tap "I told them", so that two people don't
  both go. The list shows a name and an ask, never a phone or an email, and nothing is sent to anyone.
  Only the neighbor can say yes. Coordinators also have a way in to the dashboard and to neighbors'
  reports from their home page. Before, no page linked to the dashboard, and the reports were linked
  only from there. And picking another period on the dashboard changes the numbers instead of putting
  a second page inside the first.
- **A first day that goes through, even with an old phone and no email.** Signing in no longer cares
  about capital letters in your username, and neither does your paper recovery code. (They still count
  in your password.) The paper now carries your username beside the code, because you need both. A
  second tap on "Create account" can't skip that page any more. Once a coordinator vouches for you,
  tap "I've been vouched for" and you are taken to join. After you confirm your email, you land where
  you join, not in your settings.
- **The board tells you what will really happen.** Before you accept a match it says whether the other
  person will see your details or only your name. When you post, it shows only the ways to reach you
  that would work, and a new ask still shares no phone or email unless you pick one. If we have no
  email for you, posting an ask takes you to its page, which says to come back and look, because we
  can't tell you when someone offers. If your signal drops while you post an ask, it says so and leaves
  what you typed on the screen. Saying yes twice is fine now, a yes to a match that has already closed
  is turned back, and a step that can't be done gives you a way back.
- **You can still report or block someone you were matched with, whatever they do next.** Leaving the
  community used to take both away from the other person, and so did deleting the ask. Now an ask that
  connected two neighbors is closed and taken off the board when you delete it, and the match stays. A
  coordinator can also keep someone who left from coming back in with the code. And a coordinator you
  share a block with no longer sees your phone or email on a match page.
- **The "first steps" card points the right way, and the spelling is American.** The card said "the
  spotlight above" for something that sits below it, and said it even when no one was waiting. Now it
  says "start with the ask just below these steps", and only when there is one. The last British
  spellings people could see, like "colours", "judgement" and "honoured", are gone.
- **The pictures are realistic now, and the match page got some care.** The block prints are gone.
  The new pictures look like ordinary phone photos of ordinary places. They are made with AI, nobody's
  face is in them, and the bottom of every page says so. Each picture file says it too.
  The front page has its picture on a phone too. When you and a neighbor are connected, their
  details come right under "You're connected" and the picture comes after, so a phone shows them
  sooner. On a match's timeline the circles no longer sit on the words. On a computer, the picture at the top of
  your home page sits behind the buttons now, not over them.
- **Your own ask is not "answered" while it waits.** If yours was the only one on the board, your home
  page said "Every ask has an answer right now." Now it says your ask is on the board, and that an
  offer will show up in your alerts. The list below no longer puts a "Help" link on your own ask, or
  on one that is already taken care of; those say "View".
- **You can offer to help without posting an offer first.** When nothing you have posted fits an ask,
  its page used to say so and stop there. Now it has an "Offer to help" button. You pick how the
  person can reach you, and they see that only if they say yes too. What this board does and does
  not do is on the page before you press it.
- **A new offer now opens on a way to reach you.** The page had "In-app" already picked, and the app
  has no messages of its own, so a match could end with a name and no way to call or write. It now
  opens on "Any": the email you have confirmed, and your phone number if you added one. Other
  neighbors see them only after you both say yes to a match, and coordinators from the time you
  post. Pick "In-app" if you would rather a coordinator passed messages along.
- **You can report or block the other person at any point in a match.** Those buttons showed on the
  match page only while contact details were open. Now they are there from the first proposal, and
  they stay after a match ends.
- **Cancelling an accepted match now asks first.** It closes contact for both of you and that match
  can't be reopened, and it used to take one tap.
- **The front page no longer promises that a coordinator makes every introduction.** Two neighbors
  can match on their own: one asks, another offers to help, and both say yes. A coordinator can
  still pair an ask with an offer, and is still told when a helper has not been vouched for yet.
  Only the words changed, on the front page and in the picture a shared link shows.
- **Reporting something now starts with what to do in danger.** Both report forms say to call 911
  first, because coordinators are volunteers and may not see a report right away.
- **The site now says plainly who can see your contact details, and when.** Other neighbors see
  them only after you both say yes to a match. Coordinators can see them from the time you post.
  That is how it already worked; several pages made it sound like nobody could.
- **Removing a person no longer looks like hiding a post.** The button names the person, says what
  will happen, and asks twice. Anyone who was matched with them is told the match has ended.
- **Erasing an account now really erases it.** The privacy page promised this, and no tool did it.
  Your name, email, phone, ZIP and the words in your posts go, and the page now says what stays.
  Whoever runs the board has to check for a case record about you before anything can be erased.
- **The password pages no longer send you to a coordinator for a code that may be off.** They say
  to use your recovery code, or to ask to be put in touch with the person who runs the board.
- **For people running a server:** the setup script no longer lets the server restart itself. After
  any restart the site stays down until the keys are sent again from the laptop that holds them.
- **Password reset codes from a coordinator are now off until they are turned on for a community.**
  The person who runs the board turns them on, one community at a time, where they know the
  coordinators. If codes are off in yours, a printed recovery code or a confirmed email still gets
  you back in, and the board's staff can still unlock an account.
- **Too many tries at once now gets a page that says to wait.** The site takes only a few sign-ups
  a minute from one internet connection, and a room full of people on the same Wi-Fi counts as
  one. The next person used to be told their account had no access, which was wrong: they only had
  to wait. Now the page says to wait a minute and try again. The limits are the same as before.
- **A community can now choose to be found.** A coordinator can tick "List this community in the
  public directory" in settings, and its name and description then show on a new communities page
  that anyone can open. Nothing is listed until someone ticks it, and the invite code never shows
  there: joining still takes the code from a person.
- **Your ZIP code is now stored encrypted.** It was always private, used only to put help near
  you first and never shown to anyone else. Now it is also locked under its own key, like case
  notes, so erasing that key erases the ZIP.
- **The picture a shared link shows says "neighbor" too.** The words drawn into it still had the
  British spelling after the change below; it has been redrawn, and it can no longer fall behind
  its source unnoticed.
- **"Neighbor" is spelled the American way everywhere now.** Buttons, messages, emails and help
  pages that used the British spelling now say "neighbor", like the rest of the board.
- **Erasing a name now records why with a word from a fixed list.** The permanent record of an
  erasure used to keep whatever reason the operator typed. Since that record can never be
  erased, it now keeps only one of four words (the person asked, a legal reason, safety, or
  entered by mistake), and typed text is refused before anything is erased.
- **A category can now require a tag before anyone helps in it.** Some kinds of help put a
  helper near children, like childcare and tutoring. A community can now say that only members
  whose tag a coordinator has verified, for example a Safe Environment tag, can offer or help in
  that category. Anyone can still ask. Someone without the tag sees a plain line saying what it
  takes, instead of a button that would be refused, and the person asking is shown only helpers
  who hold it. The tag is checked again when a match is accepted, so a tag taken away in between
  stops it. Coordinators set this up in the admin area, on the category.
- **In the tag review queue, an open box no longer hides the other buttons.** Opening Verify used
  to drop its box right over the Reject button, so you had to click somewhere else first. Each box
  now opens below all of a request's buttons.
- **The second step against that kind of attack is in.** The menus, confirm prompts, copy
  buttons and colour picker now run on a version of their toolkit that never turns text on a page
  into code, so browsers can refuse that outright. They all work as before. One fix came with it:
  the letter count under a new ask's title now counts as you type. Before, it sat at 0/200.
- **Pages now block one common kind of attack.** Browsers are told to run only the scripts the
  site itself put on each page, each marked with a code that changes on every visit, so a script
  or click handler slipped into a page's text no longer runs. Confirm prompts, the Print and Go
  back buttons, and the offer picker's Not now button work as before. One more step of the same
  kind is still to come.
- **Browser tabs and bookmarks now show the site's icon.** A small evergreen square with the
  "r" of reciprocalaid.network in it, the same colours as the strip along the foot of a shared
  link's preview. Before, the tab showed a blank page.
- **The admin area asks for your authenticator code, and the site has one address.** Staff who
  open the admin area now need the code from their authenticator app, the same second step the
  sign-in page already offers; anyone without one is taken to set it up first.
  www.reciprocalaid.network now forwards to reciprocalaid.network, and the sign-in pages' titles
  name the site.
- **A community's description now shows to its members.** What a coordinator writes in the
  community's Description box now appears at the top of the board and on the community's home
  page. Before, only coordinators could see it, in Settings.
- **A join link now keeps its code while you sign up.** If you scan a community's QR code or open
  its join link before you have an account, the code waits for you: sign up, confirm your email on
  the same phone or computer, and the join page has it filled in. Before, the code got lost along
  the way and you had to type it in.
- **An administrator can delete an account again.** Deleting an account from the admin pages had
  failed since the audit log was locked against changes. It works again, and deleting an account
  no longer changes the audit log at all: past entries keep the account's number, so "Who did
  what" now shows a deleted coordinator's actions as "a former member" instead of "the system".
- **"Join a community" now starts with an account.** If you are signed out, "Join a community" and
  "Start one" now take you to sign-up first, instead of a sign-in page that said "Welcome back".
  "Sign in" is still at the top of every page.
- **A link to the board now shows a preview.** Share reciprocalaid.network in a message or a post and
  it shows the board's own line and a card, not a bare title.
- **The password reset pages now say a link only goes to a confirmed email.** Since September a
  reset link is sent only to an email its owner has confirmed, but the pages never said so, and a
  person who had never confirmed one waited for an email that was not coming. Both pages now say it,
  and point to the way back in without one: a recovery code, or one from your coordinator. They
  read the same for everyone, so they still say nothing about who has an account.
- **You can give your ZIP code, and the nearest help is suggested first.** In account settings there
  is now a place for your ZIP code. The board never shows it to anyone else. When you and a neighbor have both given
  one, suggestions put the closest help first. An offer can also say how far its helper can go, in
  miles; asks farther away than that are not suggested for it. This works for US ZIP codes, and
  everything else about matching is the same.
- **You can clear the notifications you've read.** The notifications page has a "Clear read" button
  next to "Mark all read". It takes the ones you have already read off your list, out of the bell
  menu and off your hub, and leaves the unread ones where they are. Nothing is deleted: they are
  only hidden from you.
- **You can ask a neighbor whose offer fits your ask.** On your own ask, each offer listed under
  "Neighbors already offering" now has an "Ask this neighbor" button. They get a notice and can offer
  it to you with one tap, and you say yes the way you do today. Asking shares nobody's contact details
  and doesn't tie up their offer.
- **Your community can name its own areas, and help nearby is suggested first.** Coordinators can
  now list the community's areas in its settings, say which ones are next to each other, and choose
  whether posts ask for an area at all. With a list, asks and offers pick their area from it instead
  of typing one, so "Westside" and "west side" are no longer two places. Offers can carry an area
  now too, like asks. Suggestions put help from the same area first, then from a neighboring one.
  If the area is set to required, a post now really needs one; if it is turned off, none is saved.
- **Suggestions now reach close categories, and the most urgent asks come first.** On an ask, the
  offers box used to list offers from that exact category only, so a Meals ask never showed a
  Groceries offer. It now also lists offers from a few close categories (food, meals and groceries;
  home repair and yard work; tutoring and tech help), with the exact category first and the other
  one's name shown beside each. On an offer, the asks it could answer now also come from those
  close categories, and the most urgent are listed first. Everything else about matching is the same.
- **Behind the scenes, the board now says which version of itself is running.** Its health check,
  the page our uptime monitor watches, names the exact update it was built from. After an update
  goes out, we can now confirm from anywhere that it is really the one running. Nothing you can
  see changed.
- **Behind the scenes, finding a person by name now works for every record.** Coordinators can look
  someone up by their exact name without the board unlocking every record to compare. Records made
  before that lookup existed couldn't be found that way; a one-time tool now catches them up. It
  never shows anyone's name while it works. Nothing you can see changed.
- **The offers box on someone else's ask now says the offers are yours.** On an ask that isn't
  yours, that box lists only your own offers, so you can put one forward. It used to be titled
  "Neighbors already offering" and, when you had none, said "No offers in this category yet," even
  when other neighbors were offering. It now reads "Your offers that could help" and "You have no
  offers in this category."
- **A helper your community hasn't vouched for no longer gets your contact details.** When someone
  offers or volunteers to help with your ask, your email or phone now reaches them only once your
  community has vouched for them in person. Until then they see your name, and a coordinator puts you
  in touch. A coordinator or intake helper can now vouch for anyone they have met, including people
  who already confirmed an email address, and a vouch counts only in the community where it was made.
- **Behind the scenes, a second made-up parish for filming.** It lives only on the computer we
  record videos on, so the videos can show a board other than St. Brigid's. Nothing you can see
  changed.
- **When a match connects you with only a name, a coordinator now hears about it.** If the other
  person has no email or phone to share, the match page already said a coordinator could pass a
  message along, but no coordinator was ever told. Now they get a note, and your own notice says a
  coordinator will help you get in touch instead of saying contact details were shared.
- **New offers share your contact details by default, the same way asks already do.** When
  someone accepts your offer, they see the email you have confirmed, and your phone number if you
  added one, so they can reach you. If you would rather a coordinator passed messages along,
  choose "In-app" when you post. Offers you have already posted keep the setting they have.
- **There is a page for starting a board where you are.** It lists the ways to reach a person, and
  it has no form, so nothing you type there is kept. You can find it at the bottom of every page,
  under "Start one where you are."
- **The board was down from the morning of November 8 to the afternoon of November 9.** Our server
  was switched off over a late hosting bill. Nothing on it was lost. By the steward's account the
  outage alarm reached his phone at about five that morning. When it came back, the board
  stayed down for three more minutes until the steward put its keys back from his own computer,
  which is the trade-off described further down this list doing what it is meant to do. One
  night's backup, November 9, was never taken, because there was no server to take it. The full
  account is in `docs/incidents/2026-11-08-server-off-34-hours.md`.
- **A backup can no longer be cut short by someone logging out of the server.** That happened once,
  on November 10. The copy of the data had already reached our off-site storage, but the run was
  stopped before it finished its checks and before it could report in. The server now keeps a
  backup running whoever comes and goes.
- **The board no longer holds the password to our off-site backups.** It never used it. Only the
  nightly backup job on the server needs it, so now only that job has it. Nothing you see changes.
- **Changing our keys can no longer knock the board over by accident.** The tool that puts the keys
  on our server now checks what arrived before it touches anything, keeps the old copy when it makes
  a new one, and can bring the board back after the server restarts, which it could not do before.
  Nothing you see changes. This is what lets us change the keys safely before real information
  lands.
- **The check that watches our outage alarm now reads whether each alert is actually switched on.**
  Its first version read the alarm's settings from the wrong place, so it could not tell an alert
  that was paused from one that worked, and it reported all clear when it should not have. It now
  asks the right question, and it refuses to report all clear when it cannot get an answer.
- **The keys that protect sensitive information no longer sit on our server's disk.** They used to
  be written into the server's own records of the running program, where anyone who got into the
  machine would have found both the locked data and the key to it. They are now held in memory
  only, handed over from the steward's own computer each time the board is updated. Nothing you can
  see changed. One honest trade-off: if the server restarts on its own, the board stays down until
  the steward brings it back up, and we would rather be briefly offline than quietly unlocked.
- **We now check that our own outage alarm still works.** The board is watched by a service that
  is supposed to tell us the moment the site goes down. Earlier this year it was watching
  correctly for over two weeks while the setting that sends the message to a person was switched
  off, so four outages came and went and nobody was told. A new hourly check now looks at the
  alarm itself and complains loudly if it has been paused, if nobody is attached to it, or if the
  only way it can reach us is an inbox we might not read for hours.
- **Your communities come first on your account page now, and they are easier to read.** The list
  of boards you belong to used to sit below the household section, which offers to help you join
  one. The list you already have comes first, and the names are bigger.
- **The household section tells the truth when you belong to more than one community.** If your
  household was in your second community, the page said you were not in a household at all. It now
  shows each household you are in and says which community it belongs to.
- **Times on the board are in Eastern time.** Before, they showed Central time, because the board
  had never been set to a time zone.
- **The written steps for putting an update live are clearer.** Nothing you can see changed.
  Reaching our server is now a step of its own, so the commands meant for the server run there
  and not on the computer they were typed on.
- **Setting up your own board? Every address in our guides is ours now.** A few of them were made up. Now each
  one leads to our own code, or it's plainly an example that you replace with your own.
- **Our code only goes where somebody sends it.** When we change the site, a computer at GitHub tests it. It
  could also send out a ready-made copy of the program. That step is gone, and a test keeps it gone.
- **A finished copy of the site now holds only what the site runs on.** Our notes, tests and tools stay out of it, and
  so does anything new, until we let it in by name.
- **Our papers name the jobs, not the people.** Who holds a key or a coordinator's seat is written on paper, and it
  isn't in anything we put online.

## 2026-10-18

- **Old asks and offers come down on their own.** Every ask and offer has a date after which it
  comes off the board, and its owner is told. The job that does this was built but never ran on
  the live board. Now it checks every hour, and when this update went live, everything already
  past its date came down at once, with each owner told. Personal details we promise to delete
  after a set time will be deleted on schedule too; nothing on the board is old enough for that
  yet.
- **A correction to the notes for 2026-10-13.** They said an offer from another board brings an
  email only if you chose to get one. In fact emails come unless you turn them off in your
  settings (you need a confirmed address to get any), and those notes now say so.
- **The steps for putting an update live are safer.** Nothing you can see changed. The check that
  our server holds no unprotected keys used to report all clear even when it never reached the
  server; now it says it could not check. The written steps now say which computer each one runs
  on, and the steps for undoing a bad update were tried out and corrected: as written, they would
  not have undone anything.

## 2026-10-13

Fixes from the October check-up of the whole board, and the founder's answers to the questions it
left open.

- **For coordinators doing casework: consent after an emergency.** A case opened in an emergency,
  with no time to ask, can now have the person's consent recorded afterwards, from the case page.
  An admin or the coordinator handling the case records it: the person's own consent on their
  account, or consent they gave out loud or on paper, written down as theirs. From then on, if
  they withdraw it, no new notes can be added, as for any other case.
- **Coordinators keep sight of the whole board.** If a member blocks a coordinator, the two of
  them are still never matched and the member still doesn't see that coordinator's posts. But a
  coordinator can now see every post in a community they look after, so a block can't take
  someone out of their care. That coordinator doesn't get the member's contact details; another
  coordinator still can.
- **For coordinators doing casework.** When a coordinator becomes a plain member, or leaves, or is
  removed, they can no longer open the cases they started or were handling. Their open cases wait
  for an admin to hand on, and the admins get a note. Closed cases keep their name on record.
  Nothing is deleted.
- **Posts from people who left earlier.** People who left before leaving took posts down still have
  open asks and offers on the board. With this update they come down the same way: nothing is
  deleted, nobody is notified, and if they come back they choose what goes back up.
- **Connecting with other boards.** An offer from another board now arrives with its title and
  category, so you can see what you would be accepting, and you are told about it the same way as
  when a neighbor here offers: a note on the board saying which board it comes from, and an email
  too if you have confirmed your address and not turned emails off. A board that has only asked to
  connect gets no further until it is approved. It is built and still switched off.
- **If a post can't go up, the page now says why.** Before, an ask or offer whose description
  used certain words was quietly refused: the page came back with no message and your choices
  reset. Now you see the reason and your choices stay. Ordinary writing like "data:" or
  "Donations = welcome" is no longer refused, and text inside <angle brackets> is kept as you
  typed it.
- **Long titles no longer break matching.** An ask with a very long title failed at every step,
  and trying again made extra copies of the match. That's fixed.
- **You hear how a match ends.** The other person is now told when a proposal is declined, when
  a match is cancelled, and when it's marked done or not done. When an ask is fulfilled, other
  people's open offers on it close and they're thanked. An ask that reopens after a cancelled
  match gets a fresh expiry date instead of disappearing an hour later.
- **Community names that clash now work.** A name that matched an existing community, or was
  only symbols, used to fail. Now it gets its own web address.
- **Account safety.** A coordinator's reset code can no longer be used on anyone who is a
  coordinator, admin or helper in any community, or on board staff. There is one sign-in page,
  with its limits on repeated tries. Only someone verified can vouch for a neighbor, and only 30
  times an hour. Asking to change your email is limited to 10 times an hour, and an old
  confirmation link stops working once a newer address is confirmed.
- **Blocking reaches further.** Someone you blocked no longer shows up on other people's asks
  or their match pages. People already in a match together still see it.
- **For coordinators doing casework.** Opening a case no longer lets you pick, and so learn
  about, someone whose private case you can't open. The case list shows initials where a person
  hasn't been asked directly. Access can't be widened after someone withdraws consent. Follow-ups
  only go to people who can open the case. Visits saved offline on a shared tablet stay with the
  person who wrote them.
- **Records under a legal hold are kept.** An ask under a hold can't be deleted, and one that was
  ever under a hold is closed and taken off the board instead of deleted.
- **A word on the review list no longer stops a post.** If your ask, offer, match note or display
  name uses one, it goes up as you wrote it, you're told, and your community's coordinators see it
  in their review queue to look over.
- **Leaving takes your posts down, and coming back is your choice.** When you leave a community,
  your open asks and offers come off the board. Nothing is deleted. Matches still in progress are
  cancelled, and the other person is told. If you rejoin, nothing goes back up on its own: a page
  lists your old posts, and you choose which to put back and which to close. You come back as a
  member; if you were a coordinator or admin, an admin can give you the role again.
- **Blocking covers every match.** A coordinator can no longer put two people together when one
  has blocked the other, and the messages about a match no longer tell someone they were blocked.
- **Signing in is harder to get in the way of.** Someone typing wrong passwords for your username
  can no longer lock you out of a browser you have signed in on before. Changing your email now
  asks for your password, and your old address is told about the change. Printing a new recovery
  code asks for your password too. A coordinator's reset code no longer leaves a paper code behind
  for an account that has an email. A new username can't be a copy of another one in different
  capital letters, and a vouch goes to exactly the name typed. Nobody can verify their own tag.
- **New accounts confirm before they publish.** An account that hasn't confirmed its email, or
  been vouched for, can't publish a community page that visitors see.
- **Offers expire too.** An offer comes off the board 90 days after it was posted, the way asks
  expire, and you get a note so you can post it again if you can still help.
- **A closed community stays closed.** Its asks, offers, settings and pages no longer open from an
  old link.
- **For coordinators doing casework.** Search looks through every case, not only the 200 most
  recently updated. A closed case takes no new notes or follow-ups until it is reopened. When your
  4-hour sign-in for case notes runs out, you come back to the page you were on. An expired access
  grant can be renewed. Someone who has left the community can no longer withdraw a consent they wrote down.
  The case export prints local times. The access-grant form asks for a reason with no names or
  circumstances, says who can read it, and the reason is no longer copied into the notification.
- **Erasing someone helped through casework is one step.** When a person asks to be erased, their
  name, contact details and date of birth, and what every case about them says, are erased
  together, as our privacy page promises. When every case about a person has been closed for seven
  years, their name and details are erased too.
- **Connecting with other boards got a round of safety fixes.** It is built and still switched off.

## 2026-10-07

- **Contact now opens only after both people say yes.** Our front page has always said so, but
  until now one yes was enough: the person asking, the person helping, or a coordinator alone
  could accept a match and open both people's details. Now each of the two people says yes. If
  you offered to help on your own, your offer was your yes, so the asker's yes completes it. When
  a coordinator puts two people together, each of them still says yes, in either order, and a
  coordinator can never say yes for anyone. Until both have, the match waits and nothing is
  shared; the match page says who it is waiting for.
- **Coordinators can now use the join code's QR picture.** Settings shows the join code and a QR
  picture of it to print or share, but only admins could load the picture, so coordinators saw a
  broken image. Now everyone who can open settings can use it. Someone who has left the community
  still can't.
- **The demo parish shows what connecting looks like.** In the demo, saying yes to a match opened
  onto "They prefer to arrange things through the community" every time, because none of the
  made-up neighbors had a phone number or had chosen to share one. Each now has an invented number
  (555-0100 to 555-0199 are set aside for fiction) and shares it, so the demo shows a real connect.
  Nothing changes for real accounts: what you share stays your choice, and "in the app" is still
  the default.

## 2026-10-03

- **Codes by phone are built, not switched on yet.** Our first coordinator asked us to move away
  from paper. Once it's switched on, you can confirm your phone in Settings with a code we text you.
  Then if you ever forget your password, choose "Get a code by phone" on the sign-in page. A code
  works once, for 10 minutes. Your phone stays optional, and the paper code stays as a backup for
  anyone without one. For now the texts go through Google, because it's free at our size; Google
  checks that a person, not a robot, is asking for the code. It can't call a landline yet, so if you
  only have a landline, a coordinator can help you get back in.
- **Communion at home requests keep your number with the coordinators.** When someone offers to
  help with a Communion at home request, they see your name, not your phone number or email. A
  coordinator calls you to arrange the visit.
- **Locked out with only a landline? A coordinator can call you back.** They call the number
  saved on your account, never a number someone gives them, and read you a code that works once,
  for 15 minutes. You choose your own new password; they never see it.

## 2026-10-02

- **Fixes from our first coordinator's first sit-down (October 2).** She tried the board on her own
  phone and found five things that made it harder than it should be:
  - **Long names and long requests no longer run off a phone screen.** They wrap onto the next line
    instead of being cut off, and a request's title gets two lines on its card instead of one.
  - **You can see your password while you type it.** Every password box has an eye at its right
    edge. Tap the eye to see what you typed; tap the eye with the slash to hide it again.
  - **Adding an email now says what happens next.** Your email is saved only after you click the
    link we send it, so the box stayed empty and it looked like nothing worked. Settings now says
    where we sent the link, and to look in your spam or junk folder.
  - **Community colours work.** Picking a look in Settings used to be quietly undone by the colour
    pickers below it. Now your own colours apply only when you tick "Use my own colours instead",
    and a preview shows where they land: buttons, links, and the edges of cards.
  - **Settings say where each thing shows.** The pictures have names instead of file names, each
    shows a preview, every field says where it appears, and the home page picture now shows on
    phones too. The "Patron" field honestly says it isn't shown anywhere yet.
  - **Requests show their dates.** Each request shows the day it was posted, and the day it was
    done once it's done.
- **What our first coordinator asked for (October 2):**
  - **You're signed out after 15 minutes without activity.** The people she helps borrow phones
    and share family tablets, and a board left signed in is an account anyone can use. A minute
    before, the board asks "Still there?" with an "I'm still here" button. Typing counts as
    activity, so a long request you're in the middle of writing is never lost.
  - **A "Communion at home" category,** for homebound parishioners asking for someone to bring
    them communion. The board never asks for a home address: a coordinator sees the phone number
    on your account, if you've added one, and calls to arrange the visit.
  - **The copyright notice names its holder,** Jasiah Williams. The code stays free and open
    under the AGPL.

## 2026-10-01

- **Sign-up country counting is on, since October 1.** The board now counts which countries
  sign-up attempts come from, as one number per country. It blocks nobody, the check happens on our
  own server, and we never keep your internet address. Turning sign-ups away by country is still off.
- **The board was down for about four minutes on October 1,** around 5:50 in the evening Eastern
  time, while we changed one of its security keys. Nothing was lost or exposed. We put the old key
  back, found the cause, and fixed it before trying again.
- **Every backup now carries what it needs to be restored.** Nothing you can see changed. The most
  private parts of the board are locked, and until now the only copy of the locked key file lived
  on one laptop. Now a copy goes beside every nightly backup, still locked, so the backup can be
  restored even if that laptop is lost. The key that opens it stays with the steward and in a sealed
  envelope.
- **No email? You now get a recovery code on paper.** Until now, if you signed up without an
  email and forgot your password, there was no way back in. Now, when you sign up without an
  email, we show you a short code once, to write down or print. If you ever forget your password,
  choose "Have a recovery code?" on the sign-in page, type your username and the code, and set a
  new password. Each code works once, and you get a new one as soon as you use it. We don't keep a
  copy. Lost yours? Print a new one from Settings, and the old one stops working.
- **Locked out and no code? A coordinator can help, without ever knowing your password.** Standing
  with you, a coordinator can make a short code that works for 15 minutes. You type it on your own
  phone or computer and choose your new password yourself; the coordinator never sees it. Their
  name is recorded every time, and if you have a confirmed email we tell you it happened.
  Coordinators can only do this for members, never for another coordinator.
- **Helping neighbors sign up in person no longer loses accounts.** Our sign-up page quietly
  ignores forms filled in faster than a person could read them, to stop robots. A coordinator
  helping several people in a row got fast enough to trip it, and those accounts were never made,
  with no error. Coordinators and intake helpers now have a sign-up helper that skips that one
  check. Each neighbor still types their own password, and anyone without an email
  gets their recovery code right there.
- **A new role for helpers who vouch: intake helper.** Some parishes have someone who meets new
  neighbors at church and can say "yes, this is a real person" — but until now the only way to let
  them do that was to make them a full coordinator, with the moderation queue, member removal and
  the community settings that come with it. An admin can now make someone an *intake helper*
  instead. They can vouch for neighbors and help them sign up, and nothing else: no moderation, no
  settings, no hidden posts, no password resets. Everything they do is recorded with their name.
- **Coordinators can now see who did what.** A new page, linked from community settings, lists
  every vouch, role change, removal, moderation step, password reset code and settings change in
  your community, newest first, with the name of the person who did it. It covers everything already on record,
  not just what happens from today, and nobody can edit or delete it. What neighbors do privately,
  like blocking someone or raising a concern, is never shown there.
- **New sign-ups can now be limited to our pilot area, but this is switched off.** Reading the
  board stays open to anyone, anywhere. Switched on, the board can first count which countries
  sign-ups come from, as one number per country, and later turn away sign-ups from outside the
  area, with a page that explains how to run a board of your own. The country check happens on
  our own server, and we never keep your internet address. Neither part is on yet.
- **If the parish ever gets a legal demand, we can now keep just the records it covers.** Some
  information is erased on a schedule: a coordinator's private notes about a neighbor, seven years
  after their file is closed, and the name on a request made for someone else, a year after the
  request closes. Until now, keeping records for a legal matter meant pausing that erasure for
  everyone. Now we can hold only the records involved, and everyone else's information is still
  erased on time. Every hold is recorded with the name of the person who placed it.

## 2026-09-28

- **The demo parish no longer opens with a password anyone can read.** Its twelve made-up
  neighbors shared one password, and that password is written in our public code. On the live
  board that meant anyone could sign in as the demo's coordinator, and a coordinator can vouch for
  any account as a real person. We changed it on the live board, and setting the demo up again now
  comes with a step that changes it every time.
- **Signing up with an email now works like adding one later.** We save your address only after
  you click the link we send it. Two things that fixes: someone could sign up with your address
  before you did and keep you from ever using it here, and the sign-up page told anyone who asked
  whether an address already had an account. Now it answers the same way either way. If the
  address is already on an account, we email its owner a short note instead of a link.
- **Password resets now only go to an email address you've confirmed.** An address nobody had
  confirmed used to be trusted like any other, so a mistyped or planted one could receive your
  reset link. Now reset links, username reminders and notification emails only go to an address
  its owner has proven by clicking our link. Addresses already on the board start out unconfirmed,
  so check Settings: it says so if yours isn't confirmed yet, and can send the link again.
- **A practice parish you can run on your own laptop.** Thinking about a board for your parish? The
  new parish starter kit sets up a practice parish in about half an hour and walks one need from
  asked to answered, with ready-made categories, a bulletin notice and a coordinator practice
  session. The 90-day pilot guide now works for any parish, with blanks where your parish's name
  goes.
- **Updates now finish their own database step.** Nothing you can see changed. When an update
  changes how information is stored, the tool we deploy with now makes that change itself, instead
  of someone doing it by hand in the seconds after. And if an update fails partway, the tool now
  wipes the keys it carried in, instead of leaving them on the server until it next restarts.

## 2026-09-26

- **An email you add later is saved only after you confirm it.** You can join with just a username
  and add an email any time in Settings. It used to be saved the moment you typed it. Now we send a
  link to the new address and save it when you click. That also shuts a door: someone with a moment
  in your account could have swapped in their own address.

## 2026-09-23

- **A failed backup can now raise an alert.** The board backs itself up every night, and a backup
  that quietly stopped would have looked just like one that worked. Each good backup can now check
  in with an outside watcher, so a missed night raises an alarm. Switching that on for this board is
  the next step.

## 2026-09-14

- **A weekly count now checks what we say about your information.** Every week a check counts
  what's in the system. Real sign-ups are reported, and the private casework side fails the check
  if anything appears in it before the safety gate is met. It reports numbers only, never names or
  addresses.

## 2026-09-11

- **The board was offline from September 3 to 11, and it took us eight days to notice.** After a
  billing problem the server was switched off, then deleted. Our alerts only went to email. We
  rebuilt from the nightly backups, all 23 of which were intact. No casework was lost, because the
  private casework side has never held any. Better alerts are the open item.
- **We said the board held only made-up information. That was too broad.** The needs, offers and
  pages are made up for the demo, and casework has never held anything. But the accounts are real:
  people have signed up with real email addresses, which are stored as plain text so we can write
  to you. We corrected the pages that said otherwise.
- **New accounts waiting for verification were stuck in a loop.** The "look around" link on the
  waiting page led straight back to it, and without an email there was no way out. It now goes to
  the front page. The page also stops asking you to confirm an email you never gave, and says a
  coordinator can vouch for you before you join.
- **For anyone running their own board:** following our setup guide to rebuild ours turned up seven
  mistakes, all fixed. The hardening script could lock you out of your server at the next reboot;
  it now checks its work and undoes the change if anything fails. The keys that protect private
  information are no longer kept in the server's settings file; they arrive from a separate machine
  at each update.

## 2026-08-24

- **The demo parish looked alive and nobody in it could actually do anything.** If you set up a
  demo board to try this out, it arrives with twelve neighbors, a full noticeboard and a handful
  of asks and offers already in motion. In August we added a step that asks every account to
  confirm a real person is behind it before they can join a community or post — either by clicking
  an email link or by a coordinator vouching for them in person. The demo setup was never told
  about that step, so all twelve of its people were stuck at "one more step before you can post."
  You could sign in and look around, and that was it. They're now vouched for the way a real
  parish would vouch for someone it knows, so the demo behaves like the board it's demonstrating.
  Re-running the setup also repairs a demo parish that was already stuck.

## 2026-08-17

- **Our own documentation was giving two different answers about how we watch the board, so we
  fixed it.** Nothing you can see changed. Behind the scenes, seven pages disagreed about which
  system checks that the site is up and warns a human when it isn't. Some described a watcher
  running on the same machine as the board, which is a bad idea for an obvious reason: if the
  machine goes down, so does the thing meant to tell us the machine went down. Every page now
  says the same thing, and it's the outside watcher we actually decided on back in July. We also
  corrected a page that told people to switch on error reporting we deliberately keep switched
  off, because those reports can carry private information out of the building.
- **Every page was quietly reaching out to an outside server it didn't need.** The board keeps
  its own copies of the two small libraries that make pages feel responsive, with a backup copy
  on a public service in case ours ever fails to load. A bug meant the backup was fetched on
  every single page view, even though our copy was already working. On a school or office
  network that blocks outside services, that showed up as an error. Now the backup is only
  fetched if ours genuinely fails, and when it is, the browser checks it byte for byte and
  refuses it if anything has been tampered with.

## 2026-08-12

- **The person check is now real, and it never asks you to click traffic lights.** New
  accounts confirm they're human one of two ways: click the link we email you, or — if
  email isn't your thing — tell a coordinator at church your username and they vouch for
  you in person (that vouch goes on the permanent record). Until one of those happens, a
  new account can sign in and look around but can't join a community or post. Existing
  accounts aren't affected. Robots filling in the sign-up form now get quietly shown the
  door — real neighbors won't notice anything changed.
- **Who can stop this thing, and who holds the keys — written down.** Two new pages in the
  open documentation: one says who holds real authority over the board (the pastor can halt
  it with a phone call; a complaint about the steward goes to the parish office, never
  through the steward himself; succession and removal are spelled out), and one designs how
  the encryption keys stop living on the same machine as the data they protect (a sealed
  envelope that only two named people may open, together, is part of it). The
  designs become real before any real parishioner's information goes on the board.
- **How we make sure you're a person, without walling anyone out.** A written plan for
  sign-up verification: the code you're handed at church stays the front door, and each new
  account will confirm a real email address before it can post. We looked at CAPTCHAs — the
  "click all the traffic lights" puzzles — and rejected them, because they wall out exactly
  the people this board most wants to welcome.

## 2026-08-11

- **Forgot your username? The board can now tell you.** The sign-in page always offered a
  password reset; now there is a "Forgot username?" link beside it. Enter your email and the
  board sends the username registered to it. Nothing is revealed to anyone else: the page
  answers the same way whether or not it knows your address.
- **Reset emails are on the path to actually arriving.** We found that on the live server,
  "we've sent you an email" could be true in the code and false in your inbox — the message
  went to a server log. A delivery check now exists and the setup to send real email is
  written down, so this gets fixed at the root before the first parish onboards.

## 2026-07-30

- **We were telling you your contact details went to one person. They also go to your
  coordinator, and now the board says so.** Five places on this site said that once you and a
  neighbor both say yes, your phone number and email pass between the two of you alone. That was
  not true. A coordinator of your community can also see them, so there is someone accountable if
  an introduction goes wrong. The code has always worked that way and every disclosure has always
  been written into the permanent record. The words were wrong, and the words are what you read
  before deciding to trust us. The connect screen, the privacy page, the terms, the front page and
  the first-steps guide all name the coordinator now.
- **The front page no longer says the software can simply forget you.** It said sensitive records
  are encrypted so thoroughly the software itself can forget them. Our story was corrected on this
  a week ago and the front page was missed. It now says the same true thing: the things that could
  really hurt someone are encrypted each with its own key, and everyday things like a display name
  are still held in plain text.

- **A community's pages now link to each other.** Before, getting from "Our story" to "Mass times"
  meant going back to the list of pages and starting again. Each page now carries a row of its
  sibling pages across the top, in whatever order the coordinators put them in, with the one you're
  reading marked. It only ever shows pages you're allowed to open: a draft, or a page hidden after a
  report, never appears there, not even for the coordinator who can see it themselves.
- **Our story now says plainly what "forget me" does and doesn't cover.** The page used to say the
  software can simply forget someone who asks. That was more than we can promise. It now names what
  is encrypted with its own destroyable key — a case note, the identity behind a request, the name of
  the neighbor someone was asking for — and then says outright that everyday things like a display
  name, an email, or the title of an ask are still held in plain text. A promise only belongs on a
  page if the code keeps it.

## 2026-07-29

- **The board's records are now proven recoverable.** We took a real backup, carried it off this
  machine to a separate storage service, brought it back, and rebuilt a working copy of the board
  from it — the whole drill, start to finish, not just in theory. Old backups now also clean
  themselves up on schedule, both here and at the off-site copy, so nothing lingers longer than the
  thirty days we promise. And if a night ever comes when the off-site copy can't be made, the backup
  job now says so loudly instead of quietly carrying on.

## 2026-07-27

- **A small bookkeeping repair to consent records.** When a coordinator recorded consent that was
  given on a paper form, the record was filed under a label the system doesn't recognise. It is now
  filed as written consent — which is what a signed paper form is — and any record already filed the
  odd way has been corrected to match.
- **If a neighbor hasn't been asked, the board no longer acts as though they have.** When a
  coordinator opens a case for someone who has no account here, that person's name is now kept short
  on the case — initials only, with a line saying plainly that they haven't been asked directly —
  until their yes is actually recorded. And when it is recorded, it is written down as *theirs*, with
  the coordinator noted as the person who heard it, rather than being filed under the coordinator's
  own name as it was before. Whoever wrote it down can withdraw it on their behalf, and it shows up
  in their list of shared things so it can't be quietly forgotten.
- **The board now says plainly what it is, and isn't.** A new "What this is" page, linked in the
  footer, states it directly: this board brokers introductions between neighbors, and it does not
  vet people, run background checks, supervise meetings, or guarantee anyone's safety. The same words
  appear when you're about to accept a match — before contact details are exchanged, not after.
- **Reporting or blocking someone no longer requires matching with them first.** You can do both from
  any ask or offer they've posted. The neighbors you've blocked are listed in your settings, and
  coordinators have a standing link to the reports queue from their dashboard.

## 2026-07-25

- **Groundwork: the last of the linked-community repairs.** Still switched off everywhere, so
  nothing changes for you today. A community asking to link a second board now actually reaches an
  admin who can approve it, instead of waiting on an approval that could never arrive. And three
  hardening fixes underneath: a linked community must prove it holds the key it publishes, a
  malformed request now gets a clean refusal instead of an error, and a flood of confused updates
  can no longer tie up the server.
- **Groundwork: what crosses to a linked community, and what must never.** Linking two communities
  is still switched off everywhere, so nothing here changes what you see today — these are repairs
  made before it can ever be switched on. A post a coordinator has hidden now stops being offered to
  a linked community straight away, and can't be picked up by one; an offer taken off the board
  can't be sent to one. When a match across communities can't go ahead, the other side is no longer
  handed contact details on a retry. And when a link is paused or ended, contact details still
  waiting to be sent are erased rather than sitting there indefinitely.
- **Two-step sign-in now actually guards your account.** If you've set up an authenticator app,
  signing in now asks for your 6-digit code (or a saved recovery code) after your password — as the
  settings page always said it would. Before this, the code was never asked for, so the extra
  protection existed on paper only. Nothing changes if you haven't set up an authenticator.
- **What you write in a note stays where it can be erased.** The board keeps a permanent record of
  *actions* — who accepted a match, when a tag was reviewed — that by design can never be altered.
  Three spots were copying the actual words people typed (a match note, a tag-review reason) into
  that permanent record, where no erasure request could ever reach them. The record now only notes
  *that* something was written; the words themselves stay on the post, where they can still be
  corrected or removed.
- **The waiting-asks list no longer loses the asks that need it most.** On the coordinator
  dashboard, an ask where a helper had stepped up and then stepped back was counted as "already
  matched" forever — so the very asks most at risk of being forgotten never appeared in the
  waiting list. Only genuinely in-progress matches count now. Also closed a small door that let a
  signed-out visitor tell which community addresses exist by how the page failed.
- **The app can no longer report itself healthy when it isn't.** The built-in health probe used to
  answer "fine" even if the database was unreachable — a redirect fooled it before it ever really
  checked. It now checks for real, and honours the optional health token. And a safety catch for
  later: the optional error-reporting service (currently switched off) is now configured so that if
  it's ever switched on, it cannot send request contents or in-memory data off the server — the
  places a decrypted case note would sit at the moment of a crash. The old setting only *looked*
  like it promised that.
- **A block now holds everywhere on the board.** Blocking a neighbor was already keeping the two of
  you from being matched, but their name and posts could still turn up in a few places: the Pulse and
  the spotlight ask on your home screen — the first thing you see after signing in — and the
  suggestion panels on ask and offer pages. Those all respect the block now, both ways. The same
  panels also stop showing posts a coordinator has hidden.
- **Field notes sync again after a bad entry, and a lost edit now says so.** One malformed entry in
  a batch of offline visit notes used to fail the whole batch — and because the phone keeps trying,
  syncing could stay stuck for good. Bad entries are now reported one by one and the rest go
  through. Separately: if you went Back on your phone and re-sent an edited visit note, the edit
  could be dropped while the page still said "Visit saved". Now an identical re-send is quietly
  ignored as before, but an edit that can't be stored tells you plainly and points you to the note
  to amend, so nothing you wrote goes missing without you knowing.
- **Withdrawn consent now stops a handoff too.** When someone withdraws consent, their case freezes:
  no new notes can be written. Handing the case to another visitor was the one path that slipped
  past that freeze, and it carried a written summary with it. It's now frozen like everything else —
  the case can still be closed. Two related repairs: the daily overdue-reminder email now re-checks
  that the person still has access to the case before it goes out (someone who left, was removed, or
  had their access ended kept getting it), and it honours the email opt-out. And a case can no
  longer be deleted outright from the admin screens — closing a case is the only path, so finalized
  notes stay intact and the record of what happened stays whole.
- **Two rare timing faults that could undo work already done.** If a coordinator removed a neighbor
  at the same moment someone marked a match complete, the finished match could be quietly flipped
  back to cancelled and the ask put back on the board. And the hourly tidy-up that closes out
  past-due asks could close one a neighbor had just accepted — leaving them on their way to help
  while the person who asked was told it had lapsed. Both now re-read the current state before
  writing anything, so whoever acted first wins and nothing gets overwritten.
- **Tidier, safer edges around your community.** A community's name is now handled safely inside the
  "Leave this community?" prompt, so a name containing something that looks like code can't act on
  your screen. An admin who leaves can no longer pull up the community's live join code — rotating
  the code now truly closes that door. On a phone, the bottom bar no longer follows you to a
  community you aren't part of and leave you tapping links that go nowhere. And a malformed report
  or block now answers with a plain "not found" instead of an error page.
- **Tougher on password guessing and lockout tricks.** Repeated sign-in attempts on one account are
  now counted properly — a small trick that used to reset the counter no longer works — and the admin
  sign-in door is covered by the same limit. A burst of sign-up attempts using your name can no longer
  lock you out of your own sign-in. And a new password can't be the same as your username.
- **Hidden and blocked posts stay out of matches.** If a coordinator has hidden a notice — or
  removed the neighbor who posted it — it can no longer be picked up as a match, and a match on
  it can't be accepted after the fact. And when two neighbors have blocked each other, a match
  between them can't be completed, even one that was already waiting, so contact details are never
  shared across a block.
- **Steadier locks on personal information.** Quiet, under-the-hood repairs to the system that
  keeps names and case notes encrypted. Changing the master key used to stop halfway if it met a
  finalized case note; it now finishes cleanly. A case's emergency safety note is now covered by
  that key change too. And the one-time upgrade that moves older records onto the stronger lock
  can no longer snag on a single unreadable record and stall. Nothing looks different on the
  board — these keep the protections whole.

## 2026-07-22

- **The founder's name now shows in full.** The About page signature and the protocol's
  steward line read **Jasiah Williams** now, not just the first name. Nothing else on those
  pages moved.
- **Groundwork for finding a person by name.** Nothing changes on screen yet. Names on
  file stay locked (encrypted), and the board now keeps a scrambled fingerprint of each
  name that can't be turned back into the name itself. When the lookup screen arrives
  later, a coordinator will be able to type a name and find the right record — within
  their own community only — without the board ever unlocking anyone else's. People
  already on file get their fingerprint added in a later, separately approved step.

## 2026-07-18

- **The demo parish now speaks American English.** St. Brigid's sample notices traded their
  Irish turns of phrase for American ones — a ride to the 9:30 Mass instead of a lift to
  half-nine, math help instead of maths, a crib instead of a cot, the grocery run instead of
  the big shop — so a first-time American reader never mistakes the wording for a typo. Same
  twelve neighbors, same warmth; the coordinator sign-in is now **tom** (was tomas).

## 2026-07-17

- **The Identity form no longer eats your words.** Type a patron line that's a touch too
  long and the page now hands everything back — your welcome lines, your blurb, all of it —
  with a note about what to shorten, instead of bouncing you to a fresh form.
- **Every screen passes the readability bar now.** The darker quiet-grey text reached the
  last six older screens — the landing page, the join page, the board's offer cards, and
  the match pages. The automated check that runs with the demo gallery now measures zero
  accessibility violations across all nineteen screens it audits, and a test keeps the
  too-faint tints from coming back.
- **Easier to read, for everyone.** The quiet grey text across the newer screens is a
  shade darker now — enough that tired eyes and bright sunlight don't lose it. The
  filters on the board finally introduce themselves to screen readers, and the labels
  on the bottom bar are clearer too. An automated accessibility check now runs with
  every demo gallery, so this doesn't quietly slip back.
- **The demo walkthrough grew three screens.** What a visitor sees at a community's
  front door, a page in the parish's own words, and the protocol page every footer
  points home to.
- **The board wears your community's own face.** Settings gains an Identity section:
  your patron, your welcome lines, your sign-in blurb, and which of the board's scenes
  greet people on the hub and the front door. Blank keeps the warm default — nothing
  needs filling in for the board to feel finished.
- **The hub greets with your words, and they turn over daily.** Write up to ten welcome
  lines and the greeting under a member's name rotates through them, one per day — the
  same line for everyone all day. Only words your coordinators wrote ever appear.
- **The hub carries your pages.** A quiet "Your community" card shows the first few
  pages with a door to the rest. Belong to two communities? Each hub wears its own
  face, whole.
- **The demo parish tells its story.** St. Brigid's now seeds with its patron, its
  welcome lines, and four pages — the story on the front door, Mass times live, a
  ministries draft, and an old bulletin put away.

## 2026-07-16

- **Community pages are on the board.** The pages your coordinators write now show up:
  members find them under Pages on the hub and at the bottom of every screen, each one
  signed "Written by the coordinators" — always. A community can also choose pages for
  its front door, so a neighbor who isn't signed in yet can read them and find the
  join door. Private communities stay private: from the outside, a private board and no
  board at all look exactly the same.
- **Pages can be reported, like anything else on the board.** "Something wrong with this
  page?" sits at the bottom of every page. A coordinator can take a reported page off the
  board with one press, and put it back just as easily. Nothing is deleted.
- **A put-away page says so, warmly.** Following an old link to an archived page tells a
  member it was put away and may return — without teasing what it said.
- **Your community can start writing its own pages.** Coordinators and admins now have
  "Your pages" in Settings: write a draft in plain text, preview it exactly as it will
  look, and keep shaping it until it's right. Only an admin can publish — that's the
  community signing its name. Pages are never deleted, only put away, and anything put
  away can come back as a draft.
- **The protocol has a home.** The footer's "Built on the UMI Protocol" line now goes to a
  real page on this very server: /protocol/, with the plain file beside it at
  /protocol/spec.md. No outside website needed — it reads fine on an offline laptop.
- **One honest way to report a security problem.** /.well-known/security.txt now says
  exactly how to reach us, and SECURITY.md explains it in plain words. The old copies that
  pointed at addresses that didn't exist are gone.
- **Every link is a promise.** A new test fails the build if anything in the app points at
  a domain we don't actually have.
- **The promise is written down.** The rules this board lives by — who can see what, what
  gets encrypted, what gets shed and when — now exist as one document: the UMI Protocol,
  version 0.1. It was written from what the code already does, read in full, and signed off.
  Soon there'll be a page where anyone can read it.

## 2026-07-14

- **One name everywhere: Reciprocal Aid Network.** The app stopped switching between
  its old names. UMI stays as the infrastructure it's all built on.
- **The hillside has its priest** — where the page says the deed comes first, a priest
  kneels on the terraced hillside at dawn, planting with his own hands, the sun rising
  behind the church at the crest. Made carefully, as a sacred image.
- **Pictures checked for truth** — every scene was scanned for realism. The giving-hands
  print was redrawn, a stray artist's scribble came out of the basket scene, and the
  beliefs page now shows the first lake itself: water close to home.

- **The "What we believe" page opens like the story page now** — same voice, same
  conviction. Lake 0 gets its picture: the spring the other lakes are filled from.

- **Everything reads the way you'd say it** — every screen in the app got the same
  plain-language pass the story pages got: buttons, settings, empty pages, and error
  pages included.
- **Kinder dead ends** — a page you don't have access to now explains itself politely,
  and broken links get a warm page instead of a technical one.
- **The hub greets you by your first name.**
- **"What you've shared" now says it in plain words** — who can see what, in a sentence
  ("They can see your name and your email"), with a Stop sharing button and an honest note
  about what stopping does.

- **New pictures** — the scenes on the story pages and around the board are now real
  two-colour block prints: the well, the lamplit door, bread passing hand to hand, the
  shared harvest basket, the one place set, the garden hill, the notice board.
- **The widow's table shows her now** — the first scene on the beliefs page carries the
  grief it names: a widow alone at her table, head in her hands, the loaf untouched.
- **Pictures sit tighter in their frames** — the extra paper edge around each print is
  gone, so they read as prints on the page, not pictures in white boxes.
- **The widow's scene now matches the other prints** — redrawn on the same bare paper,
  her green shawl the only colour in the room.
- **Plainer section titles** — headings across the story pages are now complete
  sentences, written the way you'd say them out loud.
- **Smoother reading** — the story pages now read in full, flowing sentences.
  The dashes and clipped fragments are gone.
- **Written the way people talk** — the story pages passed a read-it-out-loud test.
  Contractions are back, and long comma-chains became short spoken sentences.

## 2026-07-13

- **For coordinators: the federation launch guide caught up with the build** — sharing beyond
  your community is now described the way it actually works (the "Share beyond this community"
  card on your own ask or offer — one press, and only the outline travels), and the one-time
  pairing code is documented where it now lives: pinned on the page, not a vanishing pop-up.
- **Fixed things you never saw** — two rounds of adversarial bug-hunting hardened security,
  robustness, federation, and theming; the build checks that guard every change were repaired and
  pinned so they can't silently drift.
- **Emails that actually arrive** — when your community's server sets up its mail account, UMI
  now sends real email for the moments that need you (someone offered on your ask, a match wants
  your yes). **Consented:** a switch in your account settings turns email off entirely — you'll
  still see everything in the app. Off means off.
- **Keyboard-friendly buttons** — every button now shows a clear focus ring when you move by
  keyboard, and disabled buttons finally look disabled.
- **Nothing renders blank anymore** — pages show all their content even if scripts fail or are
  turned off; the gentle scroll animations became pure enhancement.
- **The connect moment got its ceremony** — when both of you say yes, the page settles, warms,
  and says "You're connected." Volunteers who raised a hand without posting an offer now get the
  same welcome (that was a real bug — found and fixed).

## 2026-07-12

- **You can now report a post** — a quiet "Something wrong with this post?" on every ask and
  offer. Reports go only to your coordinators; you're never named, and you're told when it's been
  reviewed. Coordinators get a queue to hide (reversibly), keep, or dismiss.
- **First steps that guide you** — new members see three real moves on their hub (post → raise a
  hand → connect) with checkmarks that come from what you've actually done. Dismiss it once and
  it never nags again.
- **Search that finds** — the board now matches your area ("Riverside") and puts the most
  relevant result first instead of merely the newest. Filters that match nothing say so and offer
  one tap to clear.
- **Start your own community in minutes** — creating a community lands you on a setup guide:
  share the join code (one-tap copy + printable QR), pick your colours, add coordinators, post
  the first ask.
- **Resources beyond the board** — coordinators can gather trusted places to turn (legal aid,
  food, health, benefits, housing) into a directory one tap from the hub.
- **A bar you can reach with your thumb** — on phones, Hub · Board · Post · Alerts · You now live
  at the bottom of the screen where your hand actually is.
- **New artwork throughout** — the illustrations were re-carved as woodcut-style still lifes:
  two hands passing bread, the well with jugs waiting, the noticeboard with its ladder still
  leaning. No more clip-art figures.

## 2026-07-11

- **The privacy promise, in writing and in code** — a public page states exactly what UMI keeps
  and for how long, and every line on it is enforced by running code: encrypted names on old
  requests shred themselves after 12 months, closed casework after 7 years, exchanged contact
  details after 72 hours. "Deletion here is not a promise to look away; it is a lock with no key
  left in the world."
- **Sensitive cases now default to restricted** — a case nobody classifies fails safe; only the
  people named on it can read it.
- **Signing up without an email works properly** — the second person to join without an email
  no longer hits a false "already exists" error.
- **Tags and households explained in plain words** — what a tag is for (the green check means a
  coordinator confirmed it), what a household does, and two short guides: how to get a tag, and
  how to start your own UMI community.
- **Revoked badges can't masquerade** — a withdrawn verification now looks withdrawn, never like
  an innocent self-reported tag.
- **The audit log's lock now truly locks** — the deployment recipe separates the database roles
  so the append-only history can't be quietly rewritten, even by the app itself.
