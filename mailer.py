import os
import smtplib
from email.message import EmailMessage
from flask import current_app, render_template


def send_mail(to, subject, text, button, link):
    message = EmailMessage()
    message['Subject'] = subject
    message['From'] = 'Swapademy <no-reply@swapademy.local>'
    message['To'] = to
    message.set_content(f'{text}\n\n{button}: {link}\n\nIf you did not ask for this, you can ignore this email.')
    message.add_alternative(render_template('email/action.html', subject=subject, text=text,
                                            button=button, link=link), subtype='html')
    server = os.getenv('MAIL_SERVER')
    if not server:
        current_app.logger.warning('Email sending is not set up. Email for %s: %s', to, link)
        return True
    try:
        with smtplib.SMTP(server, 1025, timeout=20) as smtp:
            smtp.send_message(message)
        return True
    except (smtplib.SMTPException, OSError) as error:
        current_app.logger.error('Email to %s failed: %s', to, error)
        return False
