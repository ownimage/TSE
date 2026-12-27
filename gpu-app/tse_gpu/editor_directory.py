"""Persistent component directory with explicit context-owned reference release.

Only search paths change between versions. Dropping old roots releases ranges
that have no remaining owner, without relying on Python finalizer timing.
"""
from collections.abc import Mapping


def priority(key):
    value=key&0xffffffff
    value=((value^(value>>16))*0x7feb352d)&0xffffffff
    value=((value^(value>>15))*0x846ca68b)&0xffffffff
    return (value^(value>>16),key)


class _Node:
    def __init__(self,key,value,left=None,right=None):
        self.key,self.value,self.left,self.right=key,value.retain(),left,right
        self.priority=priority(key);self.refs=1
        self.size=1+(left.size if left else 0)+(right.size if right else 0)
        if left:left.retain()
        if right:right.retain()
    def retain(self):self.refs+=1;return self
    def release(self):
        self.refs-=1
        if self.refs:return
        value,left,right=self.value,self.left,self.right
        self.value=self.left=self.right=None
        value.release()
        if left:left.release()
        if right:right.release()


def _split(node,key):
    if node is None:return None,None
    if node.key<key:
        middle,right=_split(node.right,key);left=_Node(node.key,node.value,node.left,middle)
        if middle:middle.release()
        return left,right
    left,middle=_split(node.left,key);right=_Node(node.key,node.value,middle,node.right)
    if middle:middle.release()
    return left,right


def _put(node,key,value):
    if node is None:return _Node(key,value)
    if node.key==key:
        return node.retain() if node.value is value else _Node(key,value,node.left,node.right)
    if priority(key)<node.priority:
        left,right=_split(node,key);result=_Node(key,value,left,right)
        if left:left.release()
        if right:right.release()
        return result
    if key<node.key:
        child=_put(node.left,key,value);result=_Node(node.key,node.value,child,node.right)
    else:
        child=_put(node.right,key,value);result=_Node(node.key,node.value,node.left,child)
    child.release();return result


def _merge(left,right):
    if left is None:return right.retain() if right else None
    if right is None:return left.retain()
    if left.priority<right.priority:
        child=_merge(left.right,right);result=_Node(left.key,left.value,left.left,child)
    else:
        child=_merge(left,right.left);result=_Node(right.key,right.value,child,right.right)
    if child:child.release()
    return result


def _remove(node,key):
    if node is None:return None
    if key==node.key:return _merge(node.left,node.right)
    if key<node.key:
        child=_remove(node.left,key);result=_Node(node.key,node.value,child,node.right)
    else:
        child=_remove(node.right,key);result=_Node(node.key,node.value,node.left,child)
    if child:child.release()
    return result


class ComponentDirectory(Mapping):
    def __init__(self,root=None):self.root=root;self.refs=1
    @classmethod
    def from_mapping(cls,mapping):
        empty=cls()
        try:return empty.evolve(updates=mapping)
        finally:empty.release()
    def retain(self):self.refs+=1;return self
    def release(self):
        self.refs-=1
        if self.refs==0 and self.root:
            root=self.root;self.root=None;root.release()
    def __len__(self):return self.root.size if self.root else 0
    def __getitem__(self,key):
        node=self.root
        while node:
            if node.key==key:return node.value
            node=node.left if key<node.key else node.right
        raise KeyError(key)
    def items(self):
        stack=[];node=self.root
        while stack or node:
            while node:stack.append(node);node=node.left
            node=stack.pop();yield node.key,node.value;node=node.right
    def __iter__(self):return (key for key,_ in self.items())
    def values(self):return (value for _,value in self.items())
    def evolve(self,removed=(),updates=None):
        root=self.root.retain() if self.root else None
        try:
            for key in removed:
                if key not in self:continue
                new=_remove(root,key)
                if root:root.release()
                root=new
            for key,value in (updates or {}).items():
                new=_put(root,key,value)
                if root:root.release()
                root=new
            return ComponentDirectory(root)
        except Exception:
            if root:root.release()
            raise
