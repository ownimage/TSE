"""Persistent metadata must share paths and release exact component ownership."""
import random,unittest
from tse_gpu.editor_directory import ComponentDirectory


class Record:
    def __init__(self,value):self.value=value;self.refs=1
    def retain(self):self.refs+=1;return self
    def release(self):self.refs-=1;assert self.refs>=1


class DirectoryTests(unittest.TestCase):
    def test_large_directory_history_shares_unchanged_search_paths(self):
        records=[Record(i) for i in range(2048)]
        versions=[ComponentDirectory.from_mapping(dict(enumerate(records)))];extra=[]
        for i in range(64):
            value=Record(2048+i);extra.append(value)
            versions.append(versions[-1].evolve(updates={1000:value}))
        seen=set()
        def walk(node):
            if node is None or id(node) in seen:return
            seen.add(id(node));walk(node.left);walk(node.right)
        for version in versions:walk(version.root)
        self.assertLess(len(seen),2048+64*32)
        self.assertIs(versions[0][2000],versions[-1][2000])
        self.assertIs(versions[0][1000],records[1000]);self.assertIs(versions[-1][1000],extra[-1])
        for version in versions:version.release()
        self.assertTrue(all(v.refs==1 for v in records+extra))

    def test_branching_insert_remove_restores_keys_values_and_ownership(self):
        rng=random.Random(34);records=[];versions=[ComponentDirectory()];expected=[{}]
        for _ in range(160):
            branch=rng.randrange(len(versions));key=rng.randrange(64);value=Record(len(records));records.append(value)
            removed=(rng.randrange(64),);mapping=dict(expected[branch]);mapping.pop(removed[0],None);mapping[key]=value
            version=versions[branch].evolve(removed,updates={key:value})
            self.assertEqual(list(version.items()),sorted(mapping.items()))
            versions.append(version);expected.append(mapping)
        rng.shuffle(versions)
        for version in versions:version.release()
        self.assertTrue(all(v.refs==1 for v in records))
