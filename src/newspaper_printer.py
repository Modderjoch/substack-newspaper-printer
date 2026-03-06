from dotenv import load_dotenv
load_dotenv()
import os
import time
import email
import base64
import imaplib
import subprocess
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

EMAIL_USER = os.getenv("EMAIL_USER")
EMAIL_PASS = os.getenv("EMAIL_PASS")
IMAP_SERVER = os.getenv("IMAP_SERVER")

NEWSPAPER_NAME = os.getenv("NEWSPAPER_NAME")
FOOTER_TEXT = os.getenv("FOOTER_TEXT")

PRINTER_NAME = os.getenv("PRINTER_NAME")
PRINT_COLOR_MODE = os.getenv("PRINTER_COLOR_MODE")

OUTPUT_DIR = "output"

def process_email(body):
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    links = [line for line in lines if line.startswith("http")]

    if not links:
        print("No valid links found")
        return

    print(f"Processing {len(links)} links")

    generate_pdf(links)

def generate_pdf(links):
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    options = Options()
    options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.binary_location = "/usr/bin/chromium"

    service = Service("/usr/bin/chromedriver")
    driver = webdriver.Chrome(service=service, options=options)
    wait = WebDriverWait(driver, 20)

    try:
        driver.get("https://substackprint.com")

        # Wait for page to fully load
        wait.until(lambda d: d.execute_script("return document.readyState") == "complete")
        time.sleep(3)

        is_multi_pub = len(links) > 1

        # Switch between single- and multi publication mode based on nr of links in email
        if is_multi_pub:
            try:
                multi_radio = wait.until(EC.presence_of_element_located((By.ID, "pub-mode-multi")))
                driver.execute_script("arguments[0].click();", multi_radio)
            except:
                label = wait.until(EC.presence_of_element_located((By.XPATH, "//label[@for='pub-mode-multi']")))
                driver.execute_script("arguments[0].click();", label)

        # Populate the textarea with provided links
        textarea = wait.until(EC.visibility_of_element_located((By.ID, "substack-urls")))
        textarea.clear()
        textarea.send_keys("\n".join(links))

        if is_multi_pub and NEWSPAPER_NAME:
            try:
                title_input = wait.until(EC.presence_of_element_located((By.ID, "multi-newspaper-title")))
                title_input.clear()
                title_input.send_keys(NEWSPAPER_NAME)
            except:
                print("Could not set newspaper title")

        # Click "Go Analog!"
        go_button = wait.until(EC.element_to_be_clickable((By.XPATH, "//button[contains(., 'Go Analog')]")))
        driver.execute_script("arguments[0].click();", go_button)

        print("Submitted, waiting for pages to generate...")

        max_wait = 180
        poll_interval = 1
        stabilize_time = 5

        start_time = time.time()
        last_count = 0
        stable_since = time.time()

        while True:
            pages = driver.find_elements(By.CSS_SELECTOR, "div.newsletter-page")
            count = len(pages)

            if count != last_count:
                stable_since = time.time()
                last_count = count
            elif time.time() - stable_since >= stabilize_time:
                break

            time.sleep(poll_interval)

        print(f"All pages loaded: {last_count}")

        if is_multi_pub and FOOTER_TEXT:
            wait.until(EC.presence_of_element_located((By.CLASS_NAME, "multi-substack-disclaimer")))

            driver.execute_script("""
                const container = document.querySelector('.multi-substack-disclaimer');
                if (container && !document.querySelector('#custom-footer')) {
                    const p = document.createElement('p');
                    p.id = 'custom-footer';
                    p.textContent = arguments[0];
                    container.appendChild(p);
                }
            """, FOOTER_TEXT)

        # Wait for "Print/Save as PDF" button to appear
        print_button = wait.until(EC.element_to_be_clickable((By.XPATH, "//button[contains(., 'Print/Save as PDF')]")))
        print("PDF ready, generating file...")

        # Print to PDF via Chrome DevTools Protocol
        pdf_data = driver.execute_cdp_cmd("Page.printToPDF", {"printBackground": True})

        filename = f"newsletter_{int(time.time())}.pdf"
        path = os.path.join(OUTPUT_DIR, filename)

        # Correctly decode base64 data
        with open(path, "wb") as f:
            f.write(base64.b64decode(pdf_data['data']))

        print(f"Saved PDF: {path}")

        # Send the PDF to the default printer
        print_options = [
            "lp",
            "-d", PRINTER_NAME if PRINTER_NAME else "default",
            "-o", "sides=two-sided-long-edge"
        ]

        if PRINT_COLOR_MODE.lower() == "black":
            print_options += ["-o", "ColorModel=DeviceGray"]
        else:
            print_options += ["-o", "ColorModel=RGB"]

        print_options.append(path)

        subprocess.run(print_options, check=True)

        print(f"Sent PDF to printer (double-sided): {path}")

    finally:
        driver.quit()

def check_email():
    mail = imaplib.IMAP4_SSL(IMAP_SERVER)
    mail.login(EMAIL_USER, EMAIL_PASS)
    mail.select("inbox")

    status, messages = mail.search(None, '(UNSEEN)')
    mail_ids = messages[0].split()

    for num in mail_ids:
        status, data = mail.fetch(num, "(RFC822)")
        msg = email.message_from_bytes(data[0][1])

        body = ""

        if msg.is_multipart():
            for part in msg.walk():
                content_type = part.get_content_type()
                content_disposition = str(part.get("Content-Disposition"))

                if content_type == "text/plain" and "attachment" not in content_disposition:
                    body = part.get_payload(decode=True).decode(errors="ignore")
                    break
        else:
            body = msg.get_payload(decode=True).decode(errors="ignore")

        process_email(body)

    mail.logout()

if __name__ == "__main__":
    while True:
        try:
            check_email()
        except Exception as e:
            print(f"Error checking email: {e}")

        # wait 60 seconds before checking again
        time.sleep(60)
