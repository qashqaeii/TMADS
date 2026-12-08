cd /root/GramAds

source .venv/bin/activate

git pull --ff-only origin main

python manage.py migrate

python manage.py collectstatic --noinput

systemctl restart gramads-web.service





systemctl restart gramads-worker.service
systemctl restart gramads-beat.service
