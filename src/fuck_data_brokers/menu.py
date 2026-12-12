"""Manual mode, for humans: the paged menu."""

from . import commands, intro, pages, prompts, roster, storage, tracker


BANNER = '''
  Fuck Data Brokers
  Because "We value your privacy" is the funniest thing a data broker ever wrote.
'''


MENU = [('setup', 'Set up or edit my details', commands.do_setup), ('brokers', 'Browse brokers by region', commands.browse_brokers), ('letters', 'Prepare deletion letters for review', commands.do_letters),
        ('send', pages.MENU_SEND, commands.send_menu), ('forms', 'Brokers with only a web form', commands.do_forms), ('reply', 'A broker answered. What now?', commands.do_reply), ('chase', 'Chase the quiet ones, complain about the rest', commands.do_chase),
        ('status', 'Where things stand', lambda state: prompts.show(tracker.status(state))), ('more', 'More you can do for free', commands.do_more), ('inbox', 'Read their replies from my mailbox', commands.do_inbox), ('apps', 'Social media, shops and big tech', lambda state: prompts.show(roster.apps(state))), ('persona', 'Be someone else for the trackers', commands.persona_menu), ('business', 'Sellers of work contacts: write to them too?', commands.do_business), ('update', 'Is there a newer version?', commands.do_update), ('password', 'Is my password in a leak?', commands.do_password)]


def menu():
    try:
        intro.show_first_run_agent()
    except KeyboardInterrupt:  # Ctrl+C skips the intro, not the tool; its own finally gives the cursor back
        print()
    print(BANNER)
    pages = ((0, 4, 'Get started'), (4, 8, 'Manage requests'), (8, len(MENU), 'More tools'))
    page = 0
    while True:
        start, end, title = pages[page]
        print('\n' + title + ' (' + str(page + 1) + '/' + str(len(pages)) + ')')
        for number in range(start, end):
            print('  ' + str(number + 1) + '. ' + MENU[number][1])
        navigation = 'B. Back   ' * (page > 0) + 'F. Forward   ' * (page < len(pages) - 1)
        print('  ' + navigation + '0. Quit (Ctrl+Q)')
        try:
            choice = prompts.read_prompt('Choose an option: ').strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        number = prompts.menu_number(choice, len(MENU))
        if number == 0 or choice in ('q', 'quit'):
            if prompts.confirm_quit():
                return
            continue
        if choice in ('b', 'back', 'f', 'forward'):
            target = page + (-1 if choice in ('b', 'back') else 1)
            if 0 <= target < len(pages):
                page = target
            else:
                print('Already on the ' + ('first' if target < 0 else 'last') + ' page.')
            continue
        if number is None:
            print('Choose a listed number' + ''.join(', ' + key for key, shown in (('B', page > 0), ('F', page < len(pages) - 1)) if shown) + ' or 0.')
            continue
        def turn():
            if MENU[number - 1][0] in ('persona', 'update', 'password'):  # minutes of browsing, or no state at all: none holds the state
                return MENU[number - 1][2]()
            with storage.one_at_a_time():
                state = roster.keep_current(storage.load())
                commands.attempt(lambda: MENU[number - 1][2](state), '\n')
                storage.save(state)

        commands.attempt(turn, '\n')  # another run at work, or a state file that cannot be read, is said in plain words too
