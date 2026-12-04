"""Revise one word through the real editor, then verify the saved document."""
from selenium.webdriver import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys

from scenario import NEIGHBOR_SEED, REVIEW_SEED
from tauri_webdriver import wait_until


def test_replace_bold_undo_redo_save_and_reopen(app, review_file, neighbor_file):
    app.open_document("Review.md")
    driver = app.driver
    paragraph = '.ProseMirror[contenteditable="true"] p'
    expected = b'# Editor smoke\n\n**Revised** paragraph.\n'
    assert review_file.read_bytes() == REVIEW_SEED.encode()
    assert not app.save_button().is_enabled()

    def select_first_word(word):
        body = driver.find_element(By.CSS_SELECTOR, paragraph)
        body.click()
        keys = ActionChains(driver).send_keys(Keys.HOME).key_down(Keys.SHIFT)
        for _ in word:
            keys.send_keys(Keys.RIGHT)
        keys.key_up(Keys.SHIFT).perform()
        assert driver.execute_script('return window.getSelection().toString()') == word

    def wait_body(bold_words):
        wait_until(lambda: driver.execute_script('''
            const p = document.querySelector(arguments[0]);
            return p && [p.textContent, [...p.querySelectorAll('strong,b')].map(n => n.textContent)];
        ''', paragraph) == ['Revised paragraph.', bold_words],
            description=f'revised sentence with bold spans {bold_words}')

    select_first_word('Original')
    ActionChains(driver).send_keys('Revised').perform()
    wait_body([])
    app.wait_unsaved()
    select_first_word('Revised')
    bold_selector = '.floating-toolbar button[title="Bold"]'
    wait_until(lambda: any(b.is_displayed() for b in driver.find_elements(By.CSS_SELECTOR, bold_selector)),
               description='visible Bold button for selection')
    driver.find_element(By.CSS_SELECTOR, bold_selector).click()
    wait_body(['Revised'])
    ActionChains(driver).key_down(Keys.CONTROL).send_keys('z').key_up(Keys.CONTROL).perform()
    wait_body([])
    ActionChains(driver).key_down(Keys.CONTROL).key_down(Keys.SHIFT).send_keys('z').key_up(Keys.SHIFT).key_up(Keys.CONTROL).perform()
    wait_body(['Revised'])
    app.save_button().click()
    app.wait_saved()
    assert review_file.read_bytes() == expected
    app.restart()
    driver = app.driver
    app.open_document('Review.md')
    wait_body(['Revised'])
    assert not app.save_button().is_enabled()
    assert review_file.read_bytes() == expected
    assert neighbor_file.read_bytes() == NEIGHBOR_SEED.encode()
