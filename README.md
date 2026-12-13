# SecurePayment

T3 Secure Payment Access is a local REST API for simulated TRY payments. Customers place orders and track their own payments. Staff of the demo store share the checkout queue and can authorize, settle and refund payments. Amounts are integer kuruş.

## Run on Windows

Use Python 3.10 or newer. In PowerShell, from this directory:

```powershell
python app.py serve
```

Create one account for each role in another terminal. Use new account names if these already exist.

```powershell
python app.py add-user musteri-demo
python app.py add-user magaza-demo --role store
```

Open http://127.0.0.1:8000 in separate browser profiles (for example, one normal window and one private window). Tabs in a single profile share the session cookie. Sign in as a customer in one profile and as the store in the other.

Choose a quantity, add a note such as `<b>Ali & Ayşe</b>` and place the order. The server calculates the total and assigns the reference. Choose **Yenile** on the store screen, then click the matching reference. The receipt shows the angle brackets, both tags and the ampersand as typed. The name stays in regular type. The customer can also read the note in **Siparişlerim**.

**Çıkış** revokes the session. A page refresh clears the visible form but the session cookie can remain valid for up to one hour. Use **Çıkış** before leaving a shared computer.

## HW2 checks

Run these commands from the repository root with Python 3.10+ and Chrome, Chromium or Edge installed. Set `CHROME_PATH` if the browser is installed in a custom location.

```powershell
python -m unittest discover -v
python -m unittest discover -v -s tests/security -p 'hw2_*.py'
```

The browser renders a receipt from an isolated SQLite database in a temporary page. The test verifies that the note is exactly one text node. To also run the HTTP login, receipt and logout checks locally, install Node.js 22.4+ and run the second command with `$env:HW2_LIVE = "1"`. GitHub Actions enables this option. See [the HW2 report](docs/hw2.md) for the scope of these checks.

## API example

The store account can also create a manual payment through the API. Create a separate store account for this example:

```powershell
$token = python app.py add-user api-magaza-demo --role store
$headers = @{Authorization = "Bearer $token"}
$base = "http://127.0.0.1:8000/payments"
$body = @{reference="demo-001"; amount_minor=2590; currency="TRY"} | ConvertTo-Json
$payment = Invoke-RestMethod $base -Method Post -Headers $headers -ContentType application/json -Body $body
Invoke-RestMethod "$base/$($payment.id)/authorize" -Method Post -Headers $headers
Invoke-RestMethod "$base/$($payment.id)/simulate" -Method Post -Headers $headers
Invoke-RestMethod "${base}?reference=demo-001" -Headers $headers
Invoke-RestMethod "$base/$($payment.id)/refund" -Method Post -Headers $headers
```

The example simulates ₺25.90 and then refunds it. The payment list supports searching by reference and restricts records according to the signed-in account. Run `python -m unittest -v` for the integration checks. Security regression tests are in `tests/security` and use a temporary database.
