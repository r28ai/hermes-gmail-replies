import pytest
from gmail_replies.recipients import Person, Unanswerable, people, reply_to

ME = Person("me@example.com", "Me")
SHOP = Person("shop@example.org", "My Shop")


def message(labels=("INBOX",), **headers):
    names = {"From_": "From", "Reply_To": "Reply-To", "Message_ID": "Message-ID"}
    return {
        "id": "m1",
        "threadId": "t1",
        "labelIds": list(labels),
        "headers": {
            "Subject": "Order 1234",
            "Message-ID": "<one@x>",
            **{names.get(name, name.replace("_", "-")): value for name, value in headers.items()},
        },
    }


def to(reply):
    return [person.email for person in reply.to]


def cc(reply):
    return [person.email for person in reply.cc]


def test_a_reply_goes_to_the_sender():
    reply = reply_to(message(From_="Ada <ada@x.com>", To="me@example.com"), [ME])
    assert to(reply) == ["ada@x.com"]
    assert reply.asked_by is None


def test_reply_to_wins_and_the_change_is_noted():
    reply = reply_to(
        message(From_="Ada <ada@x.com>", Reply_To="Billing <pay@y.com>", To="me@example.com"), [ME]
    )
    assert to(reply) == ["pay@y.com"]
    assert reply.asked_by == Person("ada@x.com", "Ada")


def test_answering_my_own_sent_message_reaches_the_other_person():
    sent = message(["SENT"], From_="Me <me@example.com>", To="Support Desk <support@x.com>")
    assert to(reply_to(sent, [ME])) == ["support@x.com"]


def test_my_own_reply_to_address_does_not_bring_the_reply_back_to_me():
    sent = message(["SENT"], From_="me@example.com", Reply_To="desk@me.io", To="support@x.com")
    assert to(reply_to(sent, [ME])) == ["support@x.com"]


def test_a_sent_message_with_only_copied_people_reaches_them():
    sent = message(["SENT"], From_="me@example.com", To="me@example.com", Cc="bob@x.com")
    assert to(reply_to(sent, [ME])) == ["bob@x.com"]


def test_a_contact_form_writing_from_my_address_reaches_the_customer():
    form = message(From_="My Shop <shop@example.org>", Reply_To="cy@x.com", To="office@example.org")
    assert to(reply_to(form, [ME, SHOP])) == ["cy@x.com"]


@pytest.mark.parametrize(
    "mine", ["me+news@example.com", "ME@Example.com"], ids=["plus tag", "other case"]
)
def test_another_spelling_of_my_address_is_still_me(mine):
    sent = message(["SENT"], From_=mine, To=f"{mine}, ada@x.com")
    assert to(reply_to(sent, [ME])) == ["ada@x.com"]


def test_gmail_ignores_dots():
    sent = message(["SENT"], From_="j.doe@googlemail.com", To="jdoe@gmail.com, ada@x.com")
    assert to(reply_to(sent, [Person("j.d.o.e@gmail.com")])) == ["ada@x.com"]


def test_dots_matter_everywhere_else():
    reply = reply_to(message(From_="m.e@example.com", To="me@example.com"), [ME])
    assert to(reply) == ["m.e@example.com"]


def test_a_note_to_self_stays_with_me():
    note = message(["SENT", "INBOX"], From_="me@example.com", To="me@example.com")
    assert to(reply_to(note, [ME])) == ["me@example.com"]


def test_nobody_to_answer():
    with pytest.raises(Unanswerable, match="no address"):
        reply_to(message(["SENT"], From_="me@example.com"), [ME])


def test_a_draft_is_not_answered():
    with pytest.raises(Unanswerable, match="never sent"):
        reply_to(message(["DRAFT"], From_="me@example.com", To="ada@x.com"), [ME])


def test_reply_all_copies_the_others_once_and_never_me():
    original = message(
        From_="ada@x.com",
        To="Me <me@example.com>, bob@x.com, Ada <ADA@x.com>",
        Cc="BOB@x.com, cy@x.com, shop@example.org",
    )
    reply = reply_to(original, [ME, SHOP], reply_all=True)
    assert to(reply) == ["ada@x.com"]
    assert cc(reply) == ["bob@x.com", "cy@x.com"]


def test_others_are_not_copied_unless_asked():
    original = message(From_="ada@x.com", To="me@example.com", Cc="bob@x.com")
    assert cc(reply_to(original, [ME])) == []


def test_the_reply_comes_from_the_address_they_wrote_to():
    assert reply_to(message(From_="ada@x.com", To="shop@example.org"), [ME, SHOP]).sender == SHOP
    assert reply_to(message(From_="ada@x.com", To="list@x.com"), [ME, SHOP]).sender == ME


@pytest.mark.parametrize(
    ("original", "answered"),
    [
        ("Order 1234", "Re: Order 1234"),
        ("RE: Order 1234", "RE: Order 1234"),
        ("re: Order 1234", "re: Order 1234"),
        ("Order\r\n 1234", "Re: Order 1234"),
        ("Regarding you", "Re: Regarding you"),
        ("", "Re:"),
    ],
)
def test_re_is_added_once(original, answered):
    assert reply_to(message(From_="ada@x.com", Subject=original), [ME]).subject == answered


def test_the_conversation_is_carried_on():
    reply = reply_to(message(From_="ada@x.com", References="<a@x>\r\n <b@x>"), [ME])
    assert reply.thread_id == "t1"
    assert reply.in_reply_to == "<one@x>"
    assert reply.references == "<a@x> <b@x> <one@x>"


def test_a_message_without_an_id_still_gets_its_reply():
    reply = reply_to(message(From_="ada@x.com", Message_ID=""), [ME])
    assert (reply.in_reply_to, reply.references) == (None, None)


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("Ada <ada@x.com>", [("ada@x.com", "Ada")]),
        ("ada@x.com", [("ada@x.com", "")]),
        ("ada@x.com <ada@x.com>", [("ada@x.com", "ada@x.com")]),
        ('"Müller, Jörg" <j@x.de>, b@x.de', [("j@x.de", "Müller, Jörg"), ("b@x.de", "")]),
        ("Müller, Jörg <j@x.de>, b@x.de", [("j@x.de", "Müller, Jörg"), ("b@x.de", "")]),
        ('"a@x.com via List" <list@x.org>', [("list@x.org", "a@x.com via List")]),
        (r'"Ada \"Q\" L" <ada@x.com>', [("ada@x.com", 'Ada "Q" L')]),
        ("Team: a@x.com, b@x.com;", [("a@x.com", ""), ("b@x.com", "")]),
        ("Foo [Bar] <f@x.com>", [("f@x.com", "Foo [Bar]")]),
        ("Ada\u202e\u200b <ada@x.com>", [("ada@x.com", "Ada")]),
        ("undisclosed-recipients:;", []),
        ("<>", []),
        (None, []),
    ],
)
def test_reading_addresses(header, expected):
    assert [(p.email, p.name) for p in people(header)] == expected
