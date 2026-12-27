import json
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import urlsplit,parse_qs

import desktop
import episode_matcher as em
import season_guide as guide


class SeasonGuideTests(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        context = patch.object(desktop, "CACHE", self.root)
        context.start()
        self.addCleanup(context.stop)
        self.query = dict(op="season",showID=123,season=6)
        self.meta = dict(show="Test",season=6,tmdb_id=123,episodes=[
            dict(episode=i,title=f"London ({i})",air_date="2013-09-26",
                 overview=f"Summary {i}",runtime=22,tmdb_episode_id=700+i) for i in (1,2)])

    def test_part_names(self):
        for title in ("London (2)", "London (Part 2)", "London: Part Two", "London - Pt. II"):
            self.assertEqual(guide.split_title(title),("London",2))
        for title in ("London", "London 2013", "London (2013)", "Departure"):
            self.assertEqual(guide.split_title(title),(title,None))

    def test_parts_and_cache_timing(self):
        (self.root/"S06E01.105.srt").write_text("00:00:01,000 --> 00:42:56,500\nHello")
        (self.root/"S05E01.107.srt").write_text("")
        (self.root/"S06E01.108.srt").symlink_to(self.root/"S06E01.105.srt")
        a,b=guide.describe(self.meta,self.root)["episodes"]
        self.assertEqual(a["related"], [1,2])
        self.assertEqual(a["subtitles"],[dict(name="S06E01.105.srt",end=2576)])
        self.assertEqual(b["subtitles"],[])
        self.assertEqual(b["part"],2)
        self.assertNotIn("subtitles",self.meta["episodes"][0])

    def test_load_without_files_or_subtitle_download(self):
        with patch("episode_matcher_gui.native_keychain",return_value=None), patch.object(em,"tmdb_season",return_value=self.meta) as provider,patch.object(em,"cmd_fetch") as fetch:
            first = desktop.command(self.query)
            self.assertEqual(desktop.command(self.query),first)
            provider.assert_called_once_with(123,6)
            fetch.assert_not_called()
        self.assertEqual(first["metadata"]["episodes"][1]["overview"],"Summary 2")

    def test_old_cache_and_refresh_failure(self):
        folder=desktop.season_folder(123,6,False)
        folder.mkdir(parents=True)
        old=json.loads(json.dumps(self.meta))
        del old["episodes"][0]["air_date"]
        em.json_write(folder/"season.json",old)
        with patch("episode_matcher_gui.native_keychain",return_value=None), patch.object(em,"tmdb_season",side_effect=[OSError(),self.meta]):
            self.assertTrue(desktop.command(self.query)["warning"])
            updated=desktop.command(self.query)
            self.assertEqual(updated["metadata"]["episodes"][0]["air_date"],"2013-09-26")

    def test_labels(self):
        self.assertEqual(guide.label("London","",""),"Part unspecified")
        self.assertEqual(guide.label("London","","S06E01-1080p"),"Part unspecified")
        self.assertEqual(guide.label("London","","S06E01-02"),"Possible combined release")
        self.assertEqual(guide.label("London","show.S06E01E02.srt",""),"Possible combined release")
        self.assertEqual(guide.label("London (1)","","London.Part.2"),"Conflicting part labels")
        self.assertEqual(guide.label("London Part 2","",""),"Part 2")

    def test_listings_read_only_filtered_by_series_season_language(self):
        def row(fid,title,show=123,season=6,language="en"):
            return dict(attributes=dict(language=language,feature_details=dict(parent_tmdb_id=show,
                        season_number=season,episode_number=1,title=title),files=[dict(file_id=fid,file_name=title+".srt")]))
        results={"data":[row(1,"London"),row(2,"London Part 1"),row(3,"London Part 2"),
                         row(4,"London",show=567),row(5,"London",season=5),row(6,"London",language="de")]}
        with patch.dict("os.environ",OPENSUBTITLES_API_KEY="test"),patch.object(em,"request",return_value=results) as request:
            answer=guide.listings(guide.describe(self.meta,self.root),2)
        self.assertEqual([item["part"] for item in answer["entries"]],["Part unspecified","Part 1","Part 2"])
        self.assertEqual(request.call_count,3)
        queries=[]
        for call in request.call_args_list:
            self.assertEqual(len(call.args),2)
            url=urlsplit(call.args[0])
            self.assertEqual(url.path,"/api/v1/subtitles")
            queries.append(parse_qs(url.query))
        self.assertEqual(queries[0]["episode_number"],["2"])
        self.assertEqual(queries[-1]["query"],["london"])

    def test_refresh_can_add_episodes_but_never_renumbers_cached_subtitles(self):
        extended = dict(self.meta, episodes=self.meta["episodes"]+[
            dict(episode=3,title="Other",tmdb_episode_id=703,air_date="2013-10-03")])
        reordered = json.loads(json.dumps(extended))
        reordered["episodes"][1]["tmdb_episode_id"]=704
        refresh = dict(self.query,refresh=True)
        with patch("episode_matcher_gui.native_keychain",return_value=None),patch.object(em,"tmdb_season",side_effect=[self.meta,extended,reordered]):
            desktop.command(self.query)
            self.assertEqual(len(desktop.command(refresh)["metadata"]["episodes"]),3)
            retained=desktop.command(refresh)
            self.assertTrue(retained["warning"])
            self.assertEqual(retained["metadata"]["episodes"][1]["tmdb_episode_id"],702)

    def test_tmdb_airdate_overview_and_still(self):
        with patch.object(em,"tmdb",side_effect=[dict(name="Test"),dict(episodes=[
            dict(id=1,episode_number=1,name="London",runtime=43,air_date="2013-09-26",overview="Test synopsis",still_path="/image.jpg")])]):
            ep=em.tmdb_season(123,6)["episodes"][0]
        self.assertEqual((ep["air_date"],ep["runtime"],ep["overview"],ep["still"]),
                         ("2013-09-26",43,"Test synopsis","/image.jpg"))
