"""Фоновые vision-задачи (аудит п. 50): запуск, опрос, отмена, права."""
import os
import time
import unittest
from unittest.mock import patch

from models import Character, SiteSettings, db
from services.jobs import JobCancelled, JobRunner
from tests.base import AppTestCase


class VisionJobTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.uid = self.make_user('alice')
        self.other = self.make_user('bob')
        self.cid = self.make_character(self.uid, name='Hero')
        uploads = self.app.config['UPLOAD_FOLDER']
        os.makedirs(uploads, exist_ok=True)
        with open(os.path.join(uploads, 'avatar.png'), 'wb') as f:
            f.write(b'fake')
        with self.app.app_context():
            char = db.session.get(Character, self.cid)
            char.avatar_filename = 'avatar.png'
            s = SiteSettings.get_settings()
            s.vision_enabled = True
            s.vision_model = 'vision-mock'
            db.session.commit()
        self.login('alice')

    def _wait_job(self, job_id, timeout=5):
        deadline = time.time() + timeout
        while time.time() < deadline:
            data = self.client.get(f'/character/appearance_job/{job_id}').json
            if data['status'] != 'running':
                return data
            time.sleep(0.05)
        self.fail('задача не завершилась вовремя')

    def test_job_completes_and_saves_appearance(self):
        with patch('routes.character.generate_appearance_description',
                   return_value=(True, 'Высокая, тёмные волосы')) as mock:
            response = self.client.post(f'/character/generate_appearance/{self.cid}')
            self.assertEqual(response.status_code, 202)
            job_id = response.json['job_id']
            data = self._wait_job(job_id)
            self.assertEqual(data['status'], 'done')
            self.assertEqual(data['result']['appearance'], 'Высокая, тёмные волосы')
            self.assertEqual(data['character_id'], self.cid)
            mock.assert_called_once()
            self.assertIn('cancel_flag', mock.call_args.kwargs)
        with self.app.app_context():
            self.assertEqual(db.session.get(Character, self.cid).appearance, 'Высокая, тёмные волосы')

    def test_job_error_is_reported(self):
        with patch('routes.character.generate_appearance_description',
                   return_value=(False, 'LM Studio недоступна')):
            job_id = self.client.post(f'/character/generate_appearance/{self.cid}').json['job_id']
            data = self._wait_job(job_id)
            self.assertEqual(data['status'], 'error')
            self.assertIn('недоступна', data['error'])
        with self.app.app_context():
            self.assertEqual(db.session.get(Character, self.cid).appearance or '', '')

    def test_job_cancel(self):
        started = __import__('threading').Event()

        def slow_vision(image_path, cancel_flag=None):
            started.set()
            for _ in range(100):
                if cancel_flag.is_set():
                    raise JobCancelled()
                time.sleep(0.02)
            return True, 'never'

        with patch('routes.character.generate_appearance_description', side_effect=slow_vision):
            job_id = self.client.post(f'/character/generate_appearance/{self.cid}').json['job_id']
            self.assertTrue(started.wait(3))
            # Повторный запуск возвращает ту же задачу, а не плодит потоки
            again = self.client.post(f'/character/generate_appearance/{self.cid}')
            self.assertEqual(again.json['job_id'], job_id)
            response = self.client.post(f'/character/appearance_job/{job_id}/cancel')
            self.assertEqual(response.status_code, 200)
            data = self._wait_job(job_id)
            self.assertEqual(data['status'], 'cancelled')

    def test_job_requires_ownership(self):
        with patch('routes.character.generate_appearance_description',
                   return_value=(True, 'описание')):
            job_id = self.client.post(f'/character/generate_appearance/{self.cid}').json['job_id']
            self._wait_job(job_id)
        self.client.post('/auth/logout')
        self.login('bob')
        self.assertEqual(self.client.get(f'/character/appearance_job/{job_id}').status_code, 403)
        self.assertEqual(self.client.post(f'/character/appearance_job/{job_id}/cancel').status_code, 403)

    def test_unknown_job_404(self):
        self.assertEqual(self.client.get('/character/appearance_job/nope').status_code, 404)

    def test_vision_not_configured(self):
        with self.app.app_context():
            SiteSettings.get_settings().vision_enabled = False
            db.session.commit()
        self.assertEqual(self.client.post(f'/character/generate_appearance/{self.cid}').status_code, 400)

    def test_banned_user_cannot_start_job(self):
        from models import Ban
        with self.app.app_context():
            db.session.add(Ban(user_id=self.uid, is_permanent=True))
            db.session.commit()
        self.assertEqual(self.client.post(f'/character/generate_appearance/{self.cid}').status_code, 403)


class JobRunnerTests(unittest.TestCase):
    def test_cleanup_and_find_running(self):
        runner = JobRunner()
        runner.FINISHED_TTL = 0
        done = runner.start('t', 1, lambda cancel_flag: 'ok')
        for _ in range(100):
            if done.status == 'done':
                break
            time.sleep(0.01)
        self.assertEqual(done.status, 'done')
        self.assertIsNone(runner.find_running('t', 1))
        # завершённая задача с TTL=0 вычищается при следующем старте
        runner.start('t', 1, lambda cancel_flag: 'ok2')
        self.assertIsNone(runner.get(done.id))


if __name__ == '__main__':
    unittest.main()
