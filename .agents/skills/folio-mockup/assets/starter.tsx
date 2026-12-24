import { useState } from 'react'
import { PageHeader } from '@/components/drive/PageHeader'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'

// Replace with any component. No page wrapper is required.
export default function Mockup() {
  const [name, setName] = useState('Project brief')
  return <>
    <PageHeader title={name.trim() || 'Untitled'} actions={
      <Button variant="outline" onClick={() => setName('Project brief')}>Reset</Button>
    } />
    <label className="grid gap-1">
      <span className="font-semibold">Name</span>
      <Input value={name} onChange={event => setName(event.target.value)} />
    </label>
  </>
}
