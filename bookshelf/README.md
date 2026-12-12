# Getting started with Python on Google Cloud

This directory contains the Bookshelf app used in the
[Get started with Python][getting-started] tutorial. Follow the tutorial to
deploy and use the app.

The app is a [Flask][flask] app that stores books in Firestore and cover
images in Cloud Storage.

Note: Bookshelf is a demo app, not a production app. It has no sign-in, so
anyone who can reach the app can add, change, and delete books. Deploy it so
that only you can reach it. A production app also needs user accounts,
permissions, and limits on how much each user can upload.

## Requirements

*   Python 3.14.
*   A Google Cloud project with a Firestore database in Native mode and a
    Cloud Storage bucket named `PROJECT_ID_bucket`.

## Run the app locally

```sh
python3 -m venv env
source env/bin/activate
pip install -r requirements.txt
gunicorn -b :8080 main:app
```

The app reads these environment variables. All of them are optional.

| Variable | Purpose | Default |
|---|---|---|
| `GOOGLE_CLOUD_PROJECT` | The project that holds the database and the bucket. | The project that the client libraries find |
| `FIRESTORE_DATABASE` | The Firestore database. | `(default)` |
| `FIRESTORE_COLLECTION` | The collection that holds the books. | `books` |

The client libraries find the project from where the app runs, such as Cloud
Run or Cloud Shell. Set `GOOGLE_CLOUD_PROJECT` when they cannot find a
project, or to use a database and a bucket in another project.

## How the code is organized

*   `main.py` creates the Flask app and handles each URL.
*   `firestore.py` reads and writes the books in Firestore.
*   `storage.py` reads and writes the cover images in Cloud Storage.
*   `templates/` contains the page templates.
*   `.python-version` and `app.yaml` name the Python version to run the app
    with.
*   `.gcloudignore` lists the files that are not uploaded when you deploy,
    such as the tests.

## Cover images

The app stores each cover image in the bucket and sends it to the browser from
the `/books/BOOK_ID/image` route. The bucket and its objects stay private.

Uploads are limited to JPEG, PNG, GIF, and WebP images of up to 2 MiB.

If a request fails after the app stores a cover, for example because
Firestore is not available, the object can stay in the bucket with no book
that uses it.

## Forms from other websites

The app refuses a form that a page on another website submits from a visitor's
browser, which is known as cross-site request forgery. `main.py` checks the
`Sec-Fetch-Site` and `Origin` headers that browsers send.

## Logs and errors

The app writes log entries as lines of JSON on standard error. The `/logs`
route writes an entry of severity `NOTICE`. The `/errors` route raises an
exception, and the app writes an entry that Error Reporting reads. The error
page that the browser gets never includes the exception.

## Stylesheet

The pages load the [Bootstrap][bootstrap] 3.3.2 stylesheet from a content
delivery network. Bootstrap is a third-party library that is not part of this
repository. The `integrity` attribute in `templates/base.html` makes the
browser refuse the file if its contents change.

## Run the tests

These tests need no Google Cloud credentials:

```sh
pip install -r requirements.txt -r requirements-test.txt
pytest
```

To run the checks in `e2e_test.py` against a running copy of the app:

```sh
BOOKSHELF_URL=SERVICE_URL \
BOOKSHELF_ID_TOKEN=$(gcloud auth print-identity-token) \
pytest e2e_test.py
```

Replace `SERVICE_URL` with the URL of the Cloud Run service, or with
`http://localhost:8080` for the app on your machine. Omit `BOOKSHELF_ID_TOKEN`
if the app does not require authentication. The checks add, change, and delete
books in the database and the bucket that the app uses.

[getting-started]: https://cloud.google.com/python/docs/getting-started
[flask]: https://flask.palletsprojects.com/
[bootstrap]: https://getbootstrap.com/docs/3.3/
