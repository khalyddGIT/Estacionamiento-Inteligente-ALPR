import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useState } from 'react'

import { api } from './api/client'
import type { InferenceParams } from './api/types'
import { BatchView } from './components/batch/BatchView'
import { HistoryView } from './components/history/HistoryView'
import { Navbar } from './components/layout/Navbar'
import { SingleView } from './components/single/SingleView'
import { Tabs, TabsContent } from './components/ui/tabs'
import { VideoView } from './components/video/VideoView'

type TabKey = 'single' | 'batch' | 'video' | 'history'

export default function App() {
  const [tab, setTab] = useState<TabKey>('single')
  const [params, setParams] = useState<InferenceParams>({
    minConfidence: 0.35,
    applyPeruCorrection: true,
  })

  const queryClient = useQueryClient()

  const healthQuery = useQuery({
    queryKey: ['health'],
    queryFn: api.health,
    refetchInterval: 20000,
    retry: 1,
  })

  const historyQuery = useQuery({
    queryKey: ['history'],
    queryFn: api.history,
    retry: 1,
  })

  const refreshAfterRecognize = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ['history'] })
    void queryClient.invalidateQueries({ queryKey: ['health'] })
  }, [queryClient])

  const modelLabel = healthQuery.data
    ? `${healthQuery.data.detector_model} · ${healthQuery.data.ocr_model}`
    : 'ONNX Runtime · CPU local'

  return (
    <div className="flex h-full flex-col bg-bg text-fg">
      <Tabs
        value={tab}
        onValueChange={(value) => setTab(value as TabKey)}
        className="flex h-full min-h-0 flex-col"
      >
        <Navbar
          health={healthQuery.data}
          healthError={healthQuery.isError}
          historyCount={historyQuery.data?.length ?? 0}
        />

        <main className="min-h-0 flex-1">
          <TabsContent
            value="single"
            forceMount
            className="h-full min-h-0 data-[state=inactive]:hidden"
          >
            <SingleView
              active={tab === 'single'}
              params={params}
              onParamsChange={setParams}
              onRecognized={refreshAfterRecognize}
              modelLabel={modelLabel}
            />
          </TabsContent>

          <TabsContent
            value="batch"
            forceMount
            className="h-full min-h-0 data-[state=inactive]:hidden"
          >
            <BatchView active={tab === 'batch'} params={params} onRecognized={refreshAfterRecognize} />
          </TabsContent>

          <TabsContent
            value="video"
            forceMount
            className="h-full min-h-0 data-[state=inactive]:hidden"
          >
            <VideoView active={tab === 'video'} params={params} onRecognized={refreshAfterRecognize} />
          </TabsContent>

          <TabsContent
            value="history"
            forceMount
            className="h-full min-h-0 data-[state=inactive]:hidden"
          >
            <HistoryView />
          </TabsContent>
        </main>
      </Tabs>
    </div>
  )
}
