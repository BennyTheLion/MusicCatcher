"""Spotify metadata match and protection against mismatches."""
import unittest
from unittest.mock import patch
import test_automation
from app.services import listenbrainz, spotify, catalog_flow

A = "Bob Marley & The Wailers"
T = "Natural Mystic"
ID1 = "a"*22
ID2 = "b"*22

def row(ids, artist=A, title=T):
    return {"artist_name":artist,"track_name":title,"spotify_track_ids":ids}

def item(id, artist=A, title=T, album="Exodus"):
    return {"id":id,"artist":artist,"title":title,"album":album,
            "url":"https://open.spotify.com/track/"+id}

class ListenBrainzTests(unittest.TestCase):
    def test_first_verified_candidate(self):
        with patch.object(listenbrainz,"_lookup",return_value=[row([ID1,ID2])]), patch.object(listenbrainz,"_track_metadata",side_effect=[item(ID1,title="Natural Mystic (Live)"),item(ID2)]) as metadata:
            result=listenbrainz.discover(A,T)
        self.assertEqual(result["tracks"][0]["id"],ID2)
        self.assertEqual(metadata.call_count,2)

    def test_album_and_invalid_id(self):
        with patch.object(listenbrainz,"_lookup",return_value=[row(["evil",ID1,ID2])]), patch.object(listenbrainz,"_track_metadata",side_effect=[item(ID1,album="Other album"),item(ID2)]) as metadata:
            result=listenbrainz.discover(A,T,"Exodus")
        self.assertEqual(result["tracks"][0]["id"],ID2)
        self.assertEqual(metadata.call_args_list[0].args,(ID1,))

    def test_mismatched_input_metadata(self):
        with patch.object(listenbrainz,"_lookup",return_value=[row([ID1],artist="Other")]), patch.object(listenbrainz,"_track_metadata") as metadata:
            result=listenbrainz.discover(A,T)
        self.assertEqual(result["tracks"],[])
        metadata.assert_not_called()

    def test_public_lookup_prioritized(self):
        with patch.object(listenbrainz,"discover",return_value={"status":"ok","tracks":[item(ID1)],"catalog":"ListenBrainz"}), patch.object(spotify,"_legacy_discover") as legacy:
            result=catalog_flow.spotify_match(A,T)
        self.assertEqual(result["id"],ID1)
        legacy.assert_not_called()

    def test_offline_fallback(self):
        with patch.object(listenbrainz,"_lookup",side_effect=OSError), patch.object(spotify,"_legacy_discover",return_value={"status":"ok","tracks":[item(ID1)]}) as fallback:
            result=spotify.discover(A,T)
        self.assertEqual(result["tracks"][0]["id"],ID1)
        fallback.assert_called_once()

if __name__=="__main__":
    unittest.main()
