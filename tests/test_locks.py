"""Collector advisory lock tests. No process is signalled, started or killed."""

import os
import shutil
import tempfile
import unittest

from ingestion import CPD_SOURCE_ID, CRIME_SOURCE_ID
from ingestion.locks import LockUnavailable, lock_path, source_lock


class SourceLockTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="cva-test-")
        self.db = os.path.join(self.directory, "vehicles.sqlite")

    def tearDown(self):
        shutil.rmtree(self.directory, ignore_errors=True)

    def test_lock_file_lives_beside_the_database(self):
        path = lock_path(self.db, CRIME_SOURCE_ID)
        self.assertEqual(os.path.dirname(path), os.path.abspath(self.directory))
        self.assertTrue(os.path.basename(path).startswith("."))
        self.assertTrue(path.endswith(".lock"))

    def test_a_second_collector_on_the_same_source_is_refused(self):
        with source_lock(self.db, CRIME_SOURCE_ID):
            with self.assertRaises(LockUnavailable):
                source_lock(self.db, CRIME_SOURCE_ID).acquire()

    def test_the_lock_is_released_on_exit_and_can_be_retaken(self):
        with source_lock(self.db, CRIME_SOURCE_ID):
            pass
        with source_lock(self.db, CRIME_SOURCE_ID):
            pass
        # And after a failure inside the guarded block.
        with self.assertRaises(RuntimeError):
            with source_lock(self.db, CRIME_SOURCE_ID):
                raise RuntimeError("simulated collector failure")
        with source_lock(self.db, CRIME_SOURCE_ID):
            pass

    def test_different_sources_do_not_block_each_other(self):
        with source_lock(self.db, CRIME_SOURCE_ID):
            with source_lock(self.db, CPD_SOURCE_ID):
                pass

    def test_different_databases_do_not_block_each_other(self):
        other = os.path.join(self.directory, "other.sqlite")
        with source_lock(self.db, CRIME_SOURCE_ID):
            with source_lock(other, CRIME_SOURCE_ID):
                pass

    def test_refusal_message_names_the_source_and_nothing_private(self):
        with source_lock(self.db, CPD_SOURCE_ID):
            with self.assertRaises(LockUnavailable) as caught:
                source_lock(self.db, CPD_SOURCE_ID).acquire()
        message = str(caught.exception)
        self.assertIn(CPD_SOURCE_ID, message)
        self.assertNotIn(self.db, message)


if __name__ == "__main__":
    unittest.main()
