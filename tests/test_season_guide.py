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
        self.assertEqual(a["subtitles"],[dict(name="S06E01.105.srt",end=2576,longCut=True)])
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

    def test_provider_comparison_preserves_shift_and_split(self):
        left=dict(self.meta,episodes=self.meta["episodes"]+[dict(episode=3,title="Next")])
        right=dict(episodes=[dict(episode=1,title="London",runtime=43),dict(episode=2,title="Next")])
        rows=guide.compare(left,right)["rows"]
        self.assertIn("combined",rows[0]["issue"])
        self.assertEqual(rows[1]["issue"],"Only here")
        self.assertEqual(rows[2]["right"]["episode"],2)
        self.assertIn("Number",rows[2]["issue"])

    def test_both_providers_use_external_id(self):
        maze=dict(maze_id=174,season=6,imdb_id="tt1266020")
        with patch.object(em,"tmdb",return_value={"tv_results":[{"id":123}]}), patch.object(em,"tmdb_season",return_value=self.meta) as tmdb:
            self.assertEqual(guide.other_season(maze,None),self.meta)
            tmdb.assert_called_once_with(123,6)
        with patch.object(em,"tmdb",return_value={"imdb_id":"tt1266020"}), patch.object(em,"request",return_value=dict(id=174,externals=dict(imdb="tt1266020"))):
            self.assertEqual(guide.other_season(self.meta,lambda n,s:(n,s)),(174,6))
        with patch.object(em,"tmdb",return_value={"tv_results":[{"id":1},{"id":2}]}):
            with self.assertRaisesRegex(ValueError,"unique"):
                guide.other_season(maze,None)

    def test_maze_listings_ignore_wrong_series(self):
        maze=dict(self.meta,maze_id=174,imdb_id="tt0123456")
        del maze["tmdb_id"]
        def result(parent):
            return dict(attributes=dict(language="en",feature_details=dict(parent_imdb_id=parent,
                season_number=6,episode_number=1,title="London"),files=[dict(file_id=parent)]))
        with patch.dict("os.environ",OPENSUBTITLES_API_KEY="test"),patch.object(em,"request",return_value=dict(data=[result(123456),result(9)])) as req:
            entries=guide.listings(guide.describe(maze,self.root),1)["entries"]
            self.assertEqual([r["id"] for r in entries],[123456])
            self.assertIn("parent_imdb_id=123456",req.call_args.args[0])
            with self.assertRaisesRegex(ValueError,"IMDb"):
                guide.listings(guide.describe(dict(maze,imdb_id=None),self.root),1)

    def test_manual_choice_overrides_cache_and_downloads_once(self):
        maze=dict(maze_id=174,season=6,show="Test",imdb_id="tt1266020",episodes=self.meta["episodes"][:1])
        path=self.root/"season.json"
        em.json_write(path,maze)
        text="00:00:00,100 --> 00:20:00,000\n"+" ".join(f"phrase{i}" for i in range(120))
        (self.root/"S06E01.9.srt").write_text(text)
        args=em.argparse.Namespace(metadata=path,refs=self.root,language="en",choices={1:42},variants=3)
        with patch.dict("os.environ",OPENSUBTITLES_API_KEY="test"),patch.object(em,"opensubtitles_session",return_value=("https://example.org","login")),patch.object(guide,"listings",return_value={"entries":[{"id":42}]}),patch.object(em,"request",side_effect=[{"link":"https://example.org/file"},text.encode()]) as request:
            em.cmd_fetch(args)
            em.cmd_fetch(args)
            self.assertEqual(request.call_count,2)
            self.assertEqual(request.call_args_list[0].args[2]["file_id"],42)
        self.assertEqual(em.reference_index(self.root,maze,args.choices)[0][1][0][0],"S06E01.selected.42.srt")
        automatic=em.reference_index(self.root,maze)[0][1]
        self.assertEqual([x[0] for x in automatic],["S06E01.9.srt"])

    def test_auto_maze_avoids_combined_and_wrong_part(self):
        maze=dict(maze_id=174,season=6,show="Test",imdb_id="tt1266020",episodes=self.meta["episodes"][:1])
        path=self.root/"season.json"
        em.json_write(path,maze)
        args=em.argparse.Namespace(metadata=path,refs=self.root,language="en",variants=1)
        def row(n,title):
            return dict(attributes=dict(language="en",feature_details=dict(parent_imdb_id=1266020,
                season_number=6,episode_number=1,title=title),files=[dict(file_id=n)]))
        data=[row(10,"London"),row(11,"London Part 2"),row(12,"London Part 1")]
        with patch.dict("os.environ",OPENSUBTITLES_API_KEY="test"),patch.object(em,"opensubtitles_session",return_value=("https://example.org","login")),patch.object(em,"request",side_effect=[{"data":data},{"link":"https://example.org/file"},b"bad"]) as request:
            em.cmd_fetch(args)
            self.assertEqual(request.call_args_list[1].args[2]["file_id"],12)
            self.assertIn("parent_imdb_id=1266020",request.call_args_list[0].args[0])

    def test_long_cut_without_dialogue_and_filename(self):
        import evidence
        for duration,name in [(2590,"disc.mkv"),(1320,"Show.S06E01E02.mkv")]:
            row=dict(status="high",duration_seconds=duration,candidates=em.rank([],{}, {},self.meta,duration,"subtitle"),source=name,reason="OK")
            evidence.annotate(row,[],{}, {},self.meta,self.root)
            evidence.signals(row,[],self.meta)
            self.assertTrue(row["combined"])
            self.assertEqual(row["status"],"review")

    def test_tvmaze_account_without_tmdb(self):
        import episode_matcher_gui as gui
        from unittest.mock import Mock
        backend=Mock()
        backend.get_password.return_value=None
        with patch.dict("os.environ",{},clear=True),patch.object(gui,"native_keychain",return_value=backend),patch.object(gui,"verify_and_save_account") as login,patch.object(em,"tmdb") as tmdb:
            desktop.access(dict(op="save",OPENSUBTITLES_API_KEY="test",username="test",password="test"))
            tmdb.assert_not_called()
            login.assert_called_once()
            backend.set_password.assert_called_once()

    def test_cached_maze_guide_refreshes_id(self):
        folder=desktop.season_folder(174,6,True)
        folder.mkdir(parents=True)
        meta=dict(self.meta,maze_id=174)
        del meta["tmdb_id"]
        em.json_write(folder/"season.json",meta)
        with patch.object(desktop,"maze_season",return_value=dict(meta,imdb_id="tt1266020")):
            result=desktop.command(dict(op="season",showID=174,season=6,maze=True))
            self.assertEqual(result["metadata"]["imdb_id"],"tt1266020")
            self.assertEqual(em.json_read(folder/"season.json")["imdb_id"],"tt1266020")

    def test_broadcast_slot_vs_ad_free_combined_cut(self):
        import evidence
        for ep in self.meta["episodes"]:
            ep["runtime"]=30
        for minutes in (22,30,43):
            row=dict(status="high",duration_seconds=minutes*60,candidates=[dict(reference=None)])
            evidence.annotate(row,[],{}, {},self.meta,self.root)
            self.assertEqual("combined" in row,minutes==43)
        (self.root/"S06E01.srt").write_text("00:00:01,000 --> 00:42:56,500\nHello")
        self.assertTrue(guide.describe(self.meta,self.root)["episodes"][0]["subtitles"][0]["longCut"])

    def test_listing_order_is_numeric_with_unknown_last(self):
        records=[]
        for i,n in enumerate((10,None,2,1,2),1):
            details=dict(parent_tmdb_id=123,season_number=6,episode_number=n,title="London")
            records.append(dict(attributes=dict(language="en",feature_details=details,files=[dict(file_id=i)])))
        with patch.dict("os.environ",OPENSUBTITLES_API_KEY="test"),patch.object(em,"request",return_value=dict(data=records)):
            entries=guide.listings(guide.describe(self.meta,self.root),1)["entries"]
        self.assertEqual([e["id"] for e in entries],[4,3,5,1,2])

    def test_provider_only_entries_appear_in_episode_order(self):
        def season(numbers):
            return dict(episodes=[dict(episode=n,title=f"Episode {n}") for n in numbers])
        rows=guide.compare(season([10,1]),season([10,2,1]))["rows"]
        self.assertEqual([(row.get("left") or row["right"])["episode"] for row in rows],[1,2,10])
