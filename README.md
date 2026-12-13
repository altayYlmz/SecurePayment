# SecurePayment | HW3

SecurePayment is a local simulator for TRY payments. All amounts use integer kuruş. Use synthetic data and disposable accounts.

## Start the application

Install Python 3.10+ and Node.js 24.7+ on PATH. Node supplies Argon2id through its built-in crypto module. No pip or npm installation is needed.

Run these commands in PowerShell from the HW3 directory. Both account commands prompt for a password twice. Use a different password of 12 to 128 characters for each account. Input stays hidden while you type.

~~~powershell
python app.py add-user musteri-demo
python app.py add-user magaza-demo --role store
python app.py serve
~~~

Only create the accounts once. On later visits run just the last command. HW3 creates its own local database, named hw3.sqlite3. It does not import old API keys or orders.

Open [SecurePayment](http://127.0.0.1:8000) in two separate browser profiles. A normal window and an InPrivate window work.

1. Sign in as **musteri-demo**. Select a product, add an optional note and click **Siparişi oluştur**. Select the reference to see the receipt.
2. Sign in as **magaza-demo** in the other profile. Click **Yenile**, find that reference and choose **Provizyon al** and then **Tahsil et**.
3. Refresh the customer view to see the new status. Only staff can use **İade et**. Sign out with **Çıkış** in both windows.

A session lasts up to one hour. Reloading the page clears the visible form but does not revoke the cookie. Sign out before leaving a shared device.

## Run the tests

The tests use temporary databases. Install Edge, Chrome or Chromium for the two browser checks. For a custom location, set CHROME_PATH to the browser executable.

~~~powershell
python -m unittest discover -v
python -m unittest discover -v -s tests/security -p 'hw*.py'
~~~

For HW3 alone, change the file pattern to 'hw3_*.py'. To include the extra live HTTP browser check, set $env:HW2_LIVE = "1" before running the complete security suite. The live check needs permission to connect to loopback.

See [the HW3 report](docs/hw3.md) for the permissions table, sign-in limits and verification scope. The HW1 and HW2 reports describe their original revisions. HW3 uses session cookies for the API as well as the browser.
